# on windows, as an administrator: who may read agent.key after it was written anew, and agent --force. a server of its own on 8680
# param: where build\ and dashboard\ are. it takes the account "student" of this computer; stays away from agents of other sessions
$R=Split-Path $PSScriptRoot; $T="C:\ci-t"; New-Item -ItemType Directory "$T\srv","$T\a","$T\b" -Force | Out-Null
Copy-Item "$R\build\server.exe" "$T\srv"; Copy-Item "$R\dashboard" "$T\srv\dashboard" -Recurse -Force; Copy-Item "$R\build\agent.exe" "$T\a"; Copy-Item C:\Windows\System32\PING.EXE "$T\b\agent.exe"
$script:bad=0; function ok($w,$c,$m="") { if ($c) {"ok    $w"} else {$script:bad++; "WRONG $w  [$m]"} }
New-Item -ItemType Directory "$T\told" -Force | Out-Null; $env:CI_WHERE="$T\told"; $all=@(); function go($exe,$dir,$log,$a) { $p=Start-Process $exe -ArgumentList $a -WorkingDirectory $dir -RedirectStandardOutput "$T\$log.txt" -RedirectStandardError "$T\$log.err" -PassThru -WindowStyle Hidden; $null=$p.Handle; $script:all+=$p; $p }
function txt($l) { (Get-Content "$T\$l.txt","$T\$l.err" -Raw -ea 0) -join "`n" }
function till($f,$s=15) { for ($i=0;$i -lt $s*5;$i++) { if (& $f) {return $true}; Start-Sleep -Milliseconds 200 }; $false }
try {
$srv=go "$T\srv\server.exe" "$T\srv" srv "--port 8680 --http-port 8681"
ok "server" (till { (Test-Path "$T\srv\agents.json") -and (Test-Path "$T\srv\server.crt") })
Start-Sleep 2
$k="$T\a\agent.key"; Set-Content $k "{}"; icacls $k /inheritance:r /grant "student:(M)" "$($env:USERNAME):(F)" "Everyone:(R)" "Administrators:(F)" | Out-Null
$base="--host 127.0.0.1 --port 8680 --pin-file $T\srv\server.crt --id CI-1 --no-autostart --no-web-setup --no-view --join-key-file $T\srv\agents.json"
$D=go "$T\b\agent.exe" "$T\b" decoy "-n 200 127.0.0.1"
$A=go "$T\a\agent.exe" "$T\a" A $base
ok "joined" (till { (Get-Content $k -Raw) -match "CI-1" }) (txt A)
$acl=(icacls $k) -join " "
ok "the student may still read the key" ($acl -match "\\student:\(") $acl
ok "this account and administrators, too" ($acl -match "\\$($env:USERNAME):" -and $acl -match "Administrators:") $acl
ok "each only once" (([regex]::Matches($acl,"\\$($env:USERNAME):")).Count -eq 1 -and ([regex]::Matches($acl,"\\student:")).Count -eq 1) $acl
ok "but not everyone" ($acl -notmatch "Everyone") $acl
$B=go "$T\a\agent.exe" "$T\a" B $base; ok "a second one ends with 4" ($B.WaitForExit(12000) -and $B.ExitCode -eq 4 -and !$A.HasExited -and (txt B) -match "--force") (txt B)
$t0=Get-Date; $C=go "$T\a\agent.exe" "$T\a" C "$base --force"
ok "--force: the first one ends by itself" ($A.WaitForExit(12000) -and $A.ExitCode -eq 0) "$($A.ExitCode) $(txt C)"; "       after $([math]::Round(((Get-Date)-$t0).TotalSeconds,1)) s"
Start-Sleep 3; $E=go "$T\a\agent.exe" "$T\a" E "$base --force"; ok "ended by the next one" ($C.WaitForExit(12000) -and $C.ExitCode -eq 0) $C.ExitCode
ok "the new one had signed in" ((txt C) -match "Signed in as CI-1") (txt C)
ok "and says whom it ended" ((txt C) -match "Ended another agent") (txt C)
# the helper finds the server by what the agent wrote down
$told=Get-ChildItem "$T\told\computer-inspector-server-*.txt" -ea 0; ok "the agent writes down the address" ((Get-Content $told -ea 0) -eq "127.0.0.1:8680") $told
$pinned=[regex]::Match((txt srv),"Agent pin: ([0-9a-f-]+)").Groups[1].Value; if (!$pinned) {$pinned=$env:CI_PIN}
Set-Content "$T\h.join" ((Get-Content "$T\srv\agents.json" -Raw | ConvertFrom-Json).join_key)
$H=go "$R\build\helper.exe" $T H "--foreground --host 127.0.0.1 --port 8687 --pin $pinned --id CI-1 --key-file $T\h.key --join-file $T\h.join"
ok "the helper finds the server by that" (till { (Get-Content "$T\h.key.server" -ea 0) -eq "127.0.0.1:8680" } 25) "pin '$pinned' $(txt H)"
ok "another program called agent goes on" (!$D.HasExited)
# without the right to read the key, as at sign-in
icacls $k /remove:g $env:USERNAME student | Out-Null
Set-Content "$T\r.cmd" "@$T\a\agent.exe $base --key-file $k > $T\r.txt 2>&1".Replace(" --join-key-file $T\srv\agents.json","").Replace("--pin-file $T\srv\server.crt","--pin 0000-0000-0000-0000-0000-0000-0000-0000")
Register-ScheduledTask ci-keytest -Action (New-ScheduledTaskAction -Execute cmd.exe -Argument "/c $T\r.cmd") -Principal (New-ScheduledTaskPrincipal -UserId $env:USERNAME -LogonType Interactive -RunLevel Limited) -Force | Out-Null
Start-ScheduledTask ci-keytest; ok "no right to read the key: says so" (till { (Get-Content "$T\r.txt" -Raw -ea 0) -match "may not read" }) (Get-Content "$T\r.txt" -Raw -ea 0)
} finally { Unregister-ScheduledTask ci-keytest -Confirm:$false -ea 0; $all | % { if (!$_.HasExited) { $_.Kill() } }; Start-Sleep 1; Remove-Item $T -Recurse -Force -ea 0 }
if ($script:bad) {"$($script:bad) wrong"} else {"all good"}
