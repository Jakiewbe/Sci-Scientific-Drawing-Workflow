param(
    [string]$Source = 'examples/showcase_v3/08_flow/figure_editable.pptx',
    [string]$Out = 'build/flow_pptx_check'
)
$ErrorActionPreference = 'Stop'
$sourcePath = (Resolve-Path -LiteralPath $Source).Path
$beforeHash = (Get-FileHash -LiteralPath $sourcePath).Hash
$outputPath = (New-Item -Path $Out -ItemType Directory -Force).FullName
$copyPath = Join-Path $outputPath 'edited.pptx'
$app = New-Object -ComObject PowerPoint.Application
try {
    $deck = $app.Presentations.Open($sourcePath, $true, $false, $false)
    try {
        $slide = $deck.Slides.Item(1)
        $slide.Export((Join-Path $outputPath 'powerpoint.png'), 'PNG', 2161, 626)
        $pic = $slide.Shapes.Item('asset_s3_scene')
        $label = $slide.Shapes.Item('label_s3_view')
        $line = $slide.Shapes.Item('arrow_2')
        if ($pic.Type -ne 13 -or $line.Type -ne 9 -or $label.Type -ne 17) { throw 'Unexpected shape type' }
        $left = [double]$pic.Left
        $original = $label.TextFrame.TextRange.Text.Trim()
        $pic.Left = $left + 5
        $label.TextFrame.TextRange.Text = 'Edited coating'
        $line.Line.Weight = 2.25
        $deck.SaveCopyAs($copyPath)
        $deck.Saved = -1
    } finally {
        $deck.Close()
    }
    $copy = $app.Presentations.Open($copyPath, $true, $false, $false)
    try {
        $slide = $copy.Slides.Item(1)
        $slide.Export((Join-Path $outputPath 'edited.png'), 'PNG', 2161, 626)
        $delta = [Math]::Round(([double]$slide.Shapes.Item('asset_s3_scene').Left - $left), 3)
        $after = $slide.Shapes.Item('label_s3_view').TextFrame.TextRange.Text.Trim()
        $weight = [double]$slide.Shapes.Item('arrow_2').Line.Weight
        if ([Math]::Abs($delta-5) -gt 0.01 -or $after -ne 'Edited coating' -or $weight -ne 2.25) {
            throw 'Reopened changes did not match'
        }
        if ((Get-FileHash -LiteralPath $sourcePath).Hash -ne $beforeHash) { throw 'Source changed' }
        [ordered]@{
            source_sha256=$beforeHash
            original=$original
            reopened=$after
            picture_shift_pt=$delta
            arrow_weight_pt=$weight
        } | ConvertTo-Json | Set-Content -Encoding UTF8 (Join-Path $outputPath 'roundtrip.json')
    } finally {
        $copy.Close()
    }
} finally {
    [System.Runtime.Interopservices.Marshal]::ReleaseComObject($app) | Out-Null
}
