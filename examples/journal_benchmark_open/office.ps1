# Execute only on a Windows machine with PowerPoint. Edit isolated copies.
param([string[]]$Cases = @('01_2d','02_25d','03_3d'))
$ErrorActionPreference = 'Stop'
$root = (Resolve-Path (Join-Path $PSScriptRoot '../..')).Path
$qa = (New-Item -ItemType Directory -Force -Path (Join-Path $root 'build/journal_refs')).FullName
$powerPoint = New-Object -ComObject PowerPoint.Application
foreach ($case in $Cases) {
    $timer = [Diagnostics.Stopwatch]::StartNew()
    $master = Join-Path $PSScriptRoot "$case/figure.project/figure_editable.pptx"
    $hash = (Get-FileHash -LiteralPath $master).Hash
    $copy = Join-Path $qa "$case-edited.pptx"
    $before = Join-Path $qa "$case-powerpoint.png"
    $after = Join-Path $qa "$case-reopened.png"
    $label, $move = @{
        '01_2d' = 'sample_name', 'zoom'
        '02_25d' = 'material', 'image_s2_view'
        '03_3d' = 'carbon', 'image_s2_view'
        '04_synthesis_fabrication_flow' = 'title1', 'image_s5_view'
        '05_interface_mechanism_3d' = 'title_conductive', 'image_s2_view'
        '06_bilingual_process_3d' = 'fitting', 'image_s2_view'
        '07_multiscale_flowchart_2d' = 'title_blood', 'external_svg:s1_object:whole_panel_movable'
    }[$case]
    if (!$move) { throw "Unknown case $case" }
    $deck = $powerPoint.Presentations.Open($master, $true, $false, $false)
    try {
        $slide = $deck.Slides.Item(1)
        $count = $slide.Shapes.Count
        $h = [int][Math]::Round(2162 * $deck.PageSetup.SlideHeight / $deck.PageSetup.SlideWidth)
        $slide.Export($before, 'PNG', 2162, $h)
        $original = $slide.Shapes.Item($label).TextFrame.TextRange.Text
        $x = $slide.Shapes.Item($move).Left
        $deck.SaveCopyAs($copy, 24)
    } finally { $deck.Close() }
    $deck = $powerPoint.Presentations.Open($copy, $false, $false, $false)
    try {
        $slide = $deck.Slides.Item(1)
        $slide.Shapes.Item($label).TextFrame.TextRange.Text = "$original*"
        $slide.Shapes.Item($move).Left = $x + 3
        $deck.Save()
    } finally { $deck.Close() }
    $deck = $powerPoint.Presentations.Open($copy, $true, $false, $false)
    try {
        $slide = $deck.Slides.Item(1)
        $edited = $slide.Shapes.Item($label).TextFrame.TextRange.Text
        $dx = $slide.Shapes.Item($move).Left - $x
        if ($edited -ne "$original*" -or [Math]::Abs($dx-3) -gt .01 -or $slide.Shapes.Count -ne $count) {
            throw "PowerPoint did not retain edits for $case"
        }
        $slide.Export($after, 'PNG', 2162, $h)
        if ((Get-FileHash -LiteralPath $master).Hash -ne $hash) { throw 'Master changed' }
        $record = [ordered]@{case=$case; version=$powerPoint.Version; status='PASS'; shapes=$count;
            textObject=$label; oldText=$original; newText=$edited; movedObject=$move; deltaPt=$dx;
            masterSHA256=$hash; seconds=[Math]::Round($timer.Elapsed.TotalSeconds,2)}
        $record | ConvertTo-Json | Set-Content -LiteralPath (Join-Path $qa "$case-com.json") -Encoding utf8
        Write-Output "$case PASS $count shapes, $move moved by $dx pt"
    } finally { $deck.Close() }
}
[void][Runtime.InteropServices.Marshal]::ReleaseComObject($powerPoint)
