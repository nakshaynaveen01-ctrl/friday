# A small window of our own for testing Friday's clicking and typing. It does nothing outside itself.
Add-Type -AssemblyName System.Windows.Forms
Add-Type -AssemblyName System.Drawing
$f = New-Object System.Windows.Forms.Form
$f.Text = "Friday UI Test"; $f.Width = 520; $f.Height = 460; $f.StartPosition = 'Manual'; $f.Location = New-Object System.Drawing.Point(12, 12)
$status = New-Object System.Windows.Forms.Label; $status.Text = "Ready"; $status.Left = 10; $status.Top = 10; $status.Width = 480; $f.Controls.Add($status)
function Add-Btn($text, $left, $top, $handler) { $b = New-Object System.Windows.Forms.Button; $b.Text = $text; $b.Left = $left; $b.Top = $top; $b.Width = 110; $b.Add_Click($handler); $f.Controls.Add($b); return $b }
$null = Add-Btn "Alpha" 10 40 { $status.Text = "Alpha pressed" }
$null = Add-Btn "Beta" 130 40 { $status.Text = "Beta pressed" }
$chk = New-Object System.Windows.Forms.CheckBox; $chk.Text = "Dark mode"; $chk.Left = 250; $chk.Top = 44; $chk.Width = 120; $chk.Add_CheckedChanged({ $status.Text = $(if ($chk.Checked) { "Dark on" } else { "Dark off" }) }); $f.Controls.Add($chk)
$name = New-Object System.Windows.Forms.TextBox; $name.Left = 10; $name.Top = 90; $name.Width = 300; $name.AccessibleName = "Name"; $name.Add_TextChanged({ $status.Text = "Name: " + $name.Text }); $f.Controls.Add($name)
$notes = New-Object System.Windows.Forms.TextBox; $notes.Left = 10; $notes.Top = 130; $notes.Width = 300; $notes.Height = 80; $notes.Multiline = $true; $notes.AccessibleName = "Notes"; $notes.Add_TextChanged({ $status.Text = "Notes: " + $notes.Text }); $f.Controls.Add($notes)
$timer = New-Object System.Windows.Forms.Timer; $timer.Interval = 600
$timer.Add_Tick({ $timer.Stop(); $status.Text = "Loaded"; $null = Add-Btn "Next" 10 230 { $status.Text = "Next pressed" } })
$null = Add-Btn "Load" 130 230 { $status.Text = "Loading"; $timer.Start() }
$null = Add-Btn "Clear name" 370 230 { $name.Text = ""; $status.Text = "Cleared" }
$null = Add-Btn "Single mode" 250 230 { $notes.Visible = $false; $status.Text = "Single" }
$f.ShowDialog() | Out-Null
