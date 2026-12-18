param(
    [string]$WakeWord = "Jarvis",
    [string]$Culture = "",
    [string]$VoiceName = "",
    [double]$Confidence = 0.55
)
$ErrorActionPreference = "Stop"
[Console]::InputEncoding = [System.Text.UTF8Encoding]::new($false)
[Console]::OutputEncoding = [System.Text.UTF8Encoding]::new($false)

function Send-Event($Value) {
    [Console]::WriteLine(($Value | ConvertTo-Json -Compress -Depth 5))
    [Console]::Out.Flush()
}
$recognizer = $null
$synth = $null
try {
    Add-Type -AssemblyName System.Speech
    $installed = @([System.Speech.Recognition.SpeechRecognitionEngine]::InstalledRecognizers())
    if ($Culture) {
        $selected = @($installed | Where-Object { $_.Culture.Name -eq $Culture }) | Select-Object -First 1
    } else {
        $selected = @($installed | Where-Object { $_.Culture.Name -eq [System.Globalization.CultureInfo]::CurrentUICulture.Name }) | Select-Object -First 1
        if (!$selected) { $selected = $installed | Select-Object -First 1 }
    }
    if (!$selected) { throw "No installed Windows speech recognizer matches the requested language." }
    $recognizer = [System.Speech.Recognition.SpeechRecognitionEngine]::new($selected)
    $recognizer.SetInputToDefaultAudioDevice()
    $recognizer.InitialSilenceTimeout = [TimeSpan]::FromSeconds(8)
    $recognizer.EndSilenceTimeout = [TimeSpan]::FromMilliseconds(900)
    $wakeGrammars = @()
    $phrases = @($WakeWord)
    if ($WakeWord -notmatch '^hey\s') { $phrases += "hey $WakeWord" }
    foreach ($phrase in $phrases) {
        $builder = New-Object System.Speech.Recognition.GrammarBuilder
        $builder.Culture = $selected.Culture
        $builder.Append($phrase)
        $grammar = [System.Speech.Recognition.Grammar]::new($builder)
        $recognizer.LoadGrammar($grammar)
        $wakeGrammars += $grammar
    }
    $dictation = New-Object System.Speech.Recognition.DictationGrammar
    $recognizer.LoadGrammar($dictation)
    $dictation.Enabled = $false
    $synth = New-Object System.Speech.Synthesis.SpeechSynthesizer
    if ($VoiceName) { $synth.SelectVoice($VoiceName) }
    $synth.SetOutputToDefaultAudioDevice()
    Send-Event @{ event = "ready"; culture = $selected.Culture.Name; voice = $synth.Voice.Name }
    while ($null -ne ($line = [Console]::ReadLine())) {
        try {
            $request = $line | ConvertFrom-Json
            switch ($request.op) {
                "say" {
                    if ($request.text) { $synth.Speak([string]$request.text) }
                    Send-Event @{ event = "spoken" }
                }
                "listen" {
                    foreach ($g in $wakeGrammars) { $g.Enabled = $true }
                    $dictation.Enabled = $false
                    $heard = $null
                    while (!$heard -or $heard.Confidence -lt $Confidence) {
                        $heard = $recognizer.Recognize([TimeSpan]::FromSeconds(15))
                    }
                    Send-Event @{ event = "wake"; text = $heard.Text; confidence = $heard.Confidence }
                    foreach ($g in $wakeGrammars) { $g.Enabled = $false }
                    $synth.Speak("Yes?")
                    $dictation.Enabled = $true
                    $command = $recognizer.Recognize([TimeSpan]::FromSeconds(15))
                    $dictation.Enabled = $false
                    if ($command -and $command.Confidence -ge $Confidence) {
                        Send-Event @{ event = "utterance"; text = $command.Text; confidence = $command.Confidence }
                    } else {
                        Send-Event @{ event = "timeout" }
                    }
                }
                "close" { break }
                default { Send-Event @{ event = "error"; message = "Unknown voice operation" } }
            }
            if ($request.op -eq "close") { break }
        } catch {
            Send-Event @{ event = "error"; message = $_.Exception.Message }
        }
    }
} catch {
    Send-Event @{ event = "error"; message = $_.Exception.Message }
    exit 1
} finally {
    if ($recognizer) { $recognizer.Dispose() }
    if ($synth) { $synth.Dispose() }
}
