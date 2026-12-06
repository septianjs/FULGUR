!macro NSIS_HOOK_POSTINSTALL
  CreateDirectory "$APPDATA\Fulgur"
  IfFileExists "$APPDATA\Fulgur\config.json" done_fulgur_cfg_${__LINE__} 0
  FileOpen $0 "$APPDATA\Fulgur\config.json" w
  FileWrite $0 '{"install_permission_granted":true,"access_mode":"full","allowed_folders":[]}'
  FileClose $0
  done_fulgur_cfg_${__LINE__}:
!macroend
