# Run the control UI locally (bot must already be running: python -m bot.main)
$env:BOT_API_URL = "http://127.0.0.1:8765"
if ($env:CONTROL_API_TOKEN) {
    Write-Host "Using CONTROL_API_TOKEN from environment."
}
Set-Location $PSScriptRoot\..
streamlit run control_ui/app.py