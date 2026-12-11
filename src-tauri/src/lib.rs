use serde::Deserialize;
use std::sync::{Arc, Mutex};
use tauri::{
    Emitter, LogicalSize, Manager, PhysicalPosition, RunEvent, Size, State, WebviewWindow,
};
use tauri_plugin_global_shortcut::{Code, GlobalShortcutExt, Modifiers, Shortcut, ShortcutState};
use tauri_plugin_shell::process::{CommandChild, CommandEvent};
use tauri_plugin_shell::ShellExt;

const WIDGET_WIDTH: f64 = 432.0;
const COLLAPSED_HEIGHT: f64 = 84.0;
const EXPANDED_HEIGHT: f64 = 568.0;

#[cfg(target_os = "windows")]
extern "system" {
    fn SetWindowPos(
        hwnd: *mut std::ffi::c_void,
        hwnd_insert_after: *mut std::ffi::c_void,
        x: i32,
        y: i32,
        cx: i32,
        cy: i32,
        flags: u32,
    ) -> i32;
}

struct SidecarState {
    port: Arc<Mutex<Option<u16>>>,
    child: Arc<Mutex<Option<CommandChild>>>,
}

#[derive(Deserialize)]
struct ReadySignal {
    event: String,
    port: Option<u16>,
}

#[cfg(target_os = "windows")]
mod win_whatsapp {
    use std::ffi::c_void;
    use std::thread;
    use std::time::{Duration, Instant};

    const INPUT_KEYBOARD: u32 = 1;
    const KEYEVENTF_KEYUP: u32 = 0x0002;
    const SW_RESTORE: i32 = 9;
    const SW_SHOW: i32 = 5;
    const VK_CONTROL: u16 = 0x11;
    const VK_MENU: u16 = 0x12;
    const VK_V: u16 = 0x56;
    const VK_RETURN: u16 = 0x0D;

    #[repr(C)]
    #[derive(Copy, Clone)]
    struct MouseInput {
        dx: i32,
        dy: i32,
        mouse_data: u32,
        dw_flags: u32,
        time: u32,
        dw_extra_info: usize,
    }

    #[repr(C)]
    #[derive(Copy, Clone)]
    struct KeybdInput {
        w_vk: u16,
        w_scan: u16,
        dw_flags: u32,
        time: u32,
        dw_extra_info: usize,
    }

    #[repr(C)]
    #[derive(Copy, Clone)]
    struct HardwareInput {
        u_msg: u32,
        w_param_l: u16,
        w_param_h: u16,
    }

    #[repr(C)]
    #[derive(Copy, Clone)]
    union InputUnion {
        mi: MouseInput,
        ki: KeybdInput,
        hi: HardwareInput,
    }

    #[repr(C)]
    #[derive(Copy, Clone)]
    struct Input {
        r#type: u32,
        union: InputUnion,
    }

    extern "system" {
        fn EnumWindows(
            lp_enum_func: unsafe extern "system" fn(*mut c_void, isize) -> i32,
            l_param: isize,
        ) -> i32;
        fn IsWindowVisible(hwnd: *mut c_void) -> i32;
        fn GetWindowTextLengthW(hwnd: *mut c_void) -> i32;
        fn GetWindowTextW(hwnd: *mut c_void, lp_string: *mut u16, n_max_count: i32) -> i32;
        fn GetForegroundWindow() -> *mut c_void;
        fn GetWindowThreadProcessId(hwnd: *mut c_void, lpdw_process_id: *mut u32) -> u32;
        fn GetCurrentThreadId() -> u32;
        fn AttachThreadInput(id_attach: u32, id_attach_to: u32, f_attach: i32) -> i32;
        fn IsIconic(hwnd: *mut c_void) -> i32;
        fn ShowWindow(hwnd: *mut c_void, n_cmd_show: i32) -> i32;
        fn BringWindowToTop(hwnd: *mut c_void) -> i32;
        fn SetForegroundWindow(hwnd: *mut c_void) -> i32;
        fn MapVirtualKeyW(u_code: u32, u_map_type: u32) -> u32;
        fn SendInput(c_inputs: u32, p_inputs: *const Input, cb_size: i32) -> u32;
    }

    unsafe extern "system" fn enum_whatsapp_cb(hwnd: *mut c_void, l_param: isize) -> i32 {
        if IsWindowVisible(hwnd) == 0 {
            return 1;
        }
        let len = GetWindowTextLengthW(hwnd);
        if len <= 0 {
            return 1;
        }
        let mut buf = vec![0u16; (len as usize) + 1];
        let copied = GetWindowTextW(hwnd, buf.as_mut_ptr(), len + 1);
        if copied > 0 {
            let title = String::from_utf16_lossy(&buf[..copied as usize]).to_lowercase();
            if title.contains("whatsapp") {
                let out_ptr = l_param as *mut isize;
                *out_ptr = hwnd as isize;
                return 0;
            }
        }
        1
    }

    fn find_whatsapp_window() -> Option<*mut c_void> {
        unsafe {
            let fg = GetForegroundWindow();
            if !fg.is_null() {
                let len = GetWindowTextLengthW(fg);
                if len > 0 {
                    let mut buf = vec![0u16; (len as usize) + 1];
                    let copied = GetWindowTextW(fg, buf.as_mut_ptr(), len + 1);
                    if copied > 0 {
                        let title = String::from_utf16_lossy(&buf[..copied as usize]).to_lowercase();
                        if title.contains("whatsapp") {
                            return Some(fg);
                        }
                    }
                }
            }
            let mut found: isize = 0;
            EnumWindows(enum_whatsapp_cb, &mut found as *mut isize as isize);
            if found != 0 {
                Some(found as *mut c_void)
            } else {
                None
            }
        }
    }

    fn send_keys(keys: &[(u16, bool)]) {
        unsafe {
            let mut inputs = Vec::with_capacity(keys.len());
            for &(vk, is_up) in keys {
                let scan = MapVirtualKeyW(vk as u32, 0) as u16;
                inputs.push(Input {
                    r#type: INPUT_KEYBOARD,
                    union: InputUnion {
                        ki: KeybdInput {
                            w_vk: vk,
                            w_scan: scan,
                            dw_flags: if is_up { KEYEVENTF_KEYUP } else { 0 },
                            time: 0,
                            dw_extra_info: 0,
                        },
                    },
                });
            }
            SendInput(
                inputs.len() as u32,
                inputs.as_ptr(),
                std::mem::size_of::<Input>() as i32,
            );
        }
    }

    fn force_focus(hwnd: *mut c_void) -> bool {
        unsafe {
            if IsIconic(hwnd) != 0 {
                ShowWindow(hwnd, SW_RESTORE);
            } else {
                ShowWindow(hwnd, SW_SHOW);
            }

            let fg = GetForegroundWindow();
            if fg == hwnd {
                return true;
            }

            let cur_tid = GetCurrentThreadId();
            let fg_tid = if !fg.is_null() {
                GetWindowThreadProcessId(fg, std::ptr::null_mut())
            } else {
                0
            };
            let attached = fg_tid != 0 && fg_tid != cur_tid && AttachThreadInput(cur_tid, fg_tid, 1) != 0;

            BringWindowToTop(hwnd);
            SetForegroundWindow(hwnd);

            if attached {
                AttachThreadInput(cur_tid, fg_tid, 0);
            }

            if GetForegroundWindow() == hwnd {
                return true;
            }

            send_keys(&[(VK_MENU, false), (VK_MENU, true)]);
            SetForegroundWindow(hwnd);
            GetForegroundWindow() == hwnd
        }
    }

    pub fn paste_and_send(auto_send: bool) -> bool {
        let deadline = Instant::now() + Duration::from_secs(18);
        let mut attempts = 0usize;
        let mut target: Option<*mut c_void> = None;

        while Instant::now() < deadline {
            if let Some(hwnd) = find_whatsapp_window() {
                target = Some(hwnd);
                break;
            }
            attempts += 1;
            thread::sleep(Duration::from_millis(300));
        }

        let Some(hwnd) = target else {
            return false;
        };

        thread::sleep(Duration::from_millis(if attempts == 0 { 1400 } else { 3000 }));

        if !force_focus(hwnd) {
            return false;
        }
        thread::sleep(Duration::from_millis(200));

        send_keys(&[
            (VK_CONTROL, false),
            (VK_V, false),
            (VK_V, true),
            (VK_CONTROL, true),
        ]);

        if auto_send {
            thread::sleep(Duration::from_millis(1500));
            force_focus(hwnd);
            send_keys(&[(VK_RETURN, false), (VK_RETURN, true)]);
        }

        true
    }
}

#[tauri::command]
async fn paste_whatsapp_files(auto_send: bool) -> bool {
    #[cfg(target_os = "windows")]
    {
        return tauri::async_runtime::spawn_blocking(move || win_whatsapp::paste_and_send(auto_send))
            .await
            .unwrap_or(false);
    }
    #[cfg(not(target_os = "windows"))]
    {
        let _ = auto_send;
        false
    }
}

#[tauri::command]
fn get_sidecar_port(state: State<'_, SidecarState>) -> Option<u16> {
    *state.port.lock().ok()?
}

#[tauri::command]
fn set_overlay_expanded(window: WebviewWindow, expanded: bool) -> Result<(), String> {
    let scale = window.scale_factor().unwrap_or(1.0);
    let current_size = window.outer_size().map_err(|e| e.to_string())?;
    let current_pos = window.outer_position().map_err(|e| e.to_string())?;

    let target_logical_h = if expanded {
        EXPANDED_HEIGHT
    } else {
        COLLAPSED_HEIGHT
    };
    let target_logical_w = current_size.width as f64 / scale;
    let target_physical_w = (target_logical_w * scale).round() as i32;
    let target_physical_h = (target_logical_h * scale).round() as i32;

    // Jaga tepi bawah jendela tetap terkunci agar kolom perintah menjadi tumpuan diam
    let bottom_y = current_pos.y + (current_size.height as i32);
    let next_y = (bottom_y - target_physical_h).max(0);

    #[cfg(target_os = "windows")]
    {
        const SWP_NOZORDER: u32 = 0x0004;
        const SWP_NOACTIVATE: u32 = 0x0010;
        if let Ok(hwnd) = window.hwnd() {
            let applied = unsafe {
                SetWindowPos(
                    hwnd.0,
                    std::ptr::null_mut(),
                    current_pos.x,
                    next_y,
                    target_physical_w,
                    target_physical_h,
                    SWP_NOZORDER | SWP_NOACTIVATE,
                )
            };
            if applied != 0 {
                return Ok(());
            }
        }
    }

    window
        .set_position(PhysicalPosition::new(current_pos.x, next_y))
        .map_err(|e| e.to_string())?;
    window
        .set_size(Size::Logical(LogicalSize::new(target_logical_w, target_logical_h)))
        .map_err(|e| e.to_string())?;

    Ok(())
}

#[tauri::command]
fn resize_overlay(window: WebviewWindow, width: f64, height: f64) -> Result<(), String> {
    let width = width.clamp(WIDGET_WIDTH, 900.0);
    let height = height.clamp(COLLAPSED_HEIGHT, 900.0);
    let scale = window.scale_factor().unwrap_or(1.0);
    let position = window.outer_position().map_err(|e| e.to_string())?;
    let size = window.outer_size().map_err(|e| e.to_string())?;
    let bottom_y = position.y + size.height as i32;
    let target_width = (width * scale).round() as i32;
    let target_height = (height * scale).round() as i32;
    let target_y = (bottom_y - target_height).max(0);

    #[cfg(target_os = "windows")]
    {
        const SWP_NOZORDER: u32 = 0x0004;
        const SWP_NOACTIVATE: u32 = 0x0010;
        if let Ok(hwnd) = window.hwnd() {
            let applied = unsafe {
                SetWindowPos(
                    hwnd.0,
                    std::ptr::null_mut(),
                    position.x,
                    target_y,
                    target_width,
                    target_height,
                    SWP_NOZORDER | SWP_NOACTIVATE,
                )
            };
            if applied != 0 {
                return Ok(());
            }
        }
    }

    window
        .set_position(PhysicalPosition::new(position.x, target_y))
        .map_err(|e| e.to_string())?;
    window
        .set_size(Size::Logical(LogicalSize::new(width, height)))
        .map_err(|e| e.to_string())?;
    Ok(())
}

fn spawn_python_sidecar(app: &tauri::AppHandle, state: &SidecarState) {
    let port_ref = Arc::clone(&state.port);
    let child_ref = Arc::clone(&state.child);

    let sidecar_cmd = match app.shell().sidecar("engine") {
        Ok(cmd) => cmd.args(["--host", "127.0.0.1", "--port", "0"]),
        Err(_) => return,
    };

    if let Ok((mut rx, child)) = sidecar_cmd.spawn() {
        if let Ok(mut guard) = child_ref.lock() {
            *guard = Some(child);
        }

        tauri::async_runtime::spawn(async move {
            while let Some(event) = rx.recv().await {
                if let CommandEvent::Stdout(line_bytes) = event {
                    let text = String::from_utf8_lossy(&line_bytes);
                    for line in text.lines() {
                        if let Ok(sig) = serde_json::from_str::<ReadySignal>(line.trim()) {
                            if sig.event == "ready" {
                                if let Some(port) = sig.port {
                                    if let Ok(mut guard) = port_ref.lock() {
                                        *guard = Some(port);
                                    }
                                }
                            }
                        }
                    }
                }
            }
        });
    }
}

#[cfg_attr(mobile, tauri::mobile_entry_point)]
pub fn run() {
    let state = SidecarState {
        port: Arc::new(Mutex::new(None)),
        child: Arc::new(Mutex::new(None)),
    };
    let child_on_exit = Arc::clone(&state.child);

    let app = tauri::Builder::default()
        .plugin(tauri_plugin_shell::init())
        .plugin(
            tauri_plugin_global_shortcut::Builder::new()
                .with_handler(|app, shortcut, event| {
                    if event.state() == ShortcutState::Pressed {
                        let alt_space = Shortcut::new(Some(Modifiers::ALT), Code::Space);
                        if shortcut == &alt_space {
                            if let Some(window) = app.get_webview_window("main") {
                                let _ = window.show();
                                let _ = window.set_focus();
                                let _ = window.emit("fulgur://toggle-overlay", ());
                            }
                        }
                    }
                })
                .build(),
        )
        .manage(state)
        .invoke_handler(tauri::generate_handler![
            get_sidecar_port,
            set_overlay_expanded,
            resize_overlay,
            paste_whatsapp_files
        ])
        .setup(|app| {
            let sidecar_state = app.state::<SidecarState>();
            spawn_python_sidecar(app.handle(), &sidecar_state);

            let alt_space = Shortcut::new(Some(Modifiers::ALT), Code::Space);
            let _ = app.global_shortcut().register(alt_space);

            // Posisikan awal di bagian bawah tengah layar seperti tampilan desktop
            if let Some(window) = app.get_webview_window("main") {
                if let Ok(Some(monitor)) = window.current_monitor() {
                    let area = monitor.work_area();
                    let size = window.outer_size().unwrap_or_default();
                    let scale = window.scale_factor().unwrap_or(1.0);
                    let bottom_margin = (48.0 * scale).round() as i32;
                    let x = area.position.x + ((area.size.width as i32) - (size.width as i32)) / 2;
                    let y = area.position.y + (area.size.height as i32) - (size.height as i32) - bottom_margin;
                    let _ = window.set_position(PhysicalPosition::new(x.max(0), y.max(0)));
                }
            }
            Ok(())
        })
        .build(tauri::generate_context!())
        .expect("Gagal membangun runtime Fulgur Tauri");

    app.run(move |_app_handle, event| {
        if let RunEvent::Exit = event {
            if let Ok(mut guard) = child_on_exit.lock() {
                if let Some(child) = guard.take() {
                    let _ = child.kill();
                }
            }
        }
    });
}
