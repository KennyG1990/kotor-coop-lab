<#
.SYNOPSIS
    Idempotently syncs standalone atomic spec sheets (docs/specs/*.md) into GitHub Issues and GitHub Projects v2.
.EXAMPLE
    .\tools\sync_github_projects.ps1 -DryRun
    .\tools\sync_github_projects.ps1 -Owner KennyG1990 -Repo KennyG1990/kotor-unscripted -ProjectNumber 1
#>
[CmdletBinding()]
param(
    [string]$Owner = 'KennyG1990',
    [string]$Repo = 'KennyG1990/kotor-unscripted',
    [int]$ProjectNumber = 0,
    [string]$ProjectTitle = 'KotOR: Unscripted',
    [string]$SpecsDir = '',
    [switch]$SkipProject,
    [switch]$DryRun
)

$ErrorActionPreference = 'Stop'

if ([string]::IsNullOrWhiteSpace($SpecsDir)) {
    $SpecsDir = Join-Path $PSScriptRoot '..\docs\specs'
}

$RequiredMetaKeys = @('id', 'title', 'repo', 'milestone', 'status', 'labels')
$AllowedStatuses = @('Todo', 'In Progress', 'Done', 'Deferred')
$RequiredHeadings = @(
    '## Problem',
    '## Scope & Target Functions',
    '## Design & Contracts',
    '## Acceptance Criteria',
    '## Negative & Edge-Case Checks',
    '## Validation'
)

function Get-ProjectStatusName {
    param([string]$SpecStatus)
    switch ($SpecStatus) {
        'Done' { return 'Done' }
        'In Progress' { return 'In Progress' }
        default { return 'Todo' }
    }
}

function Parse-SpecSheet {
    param([System.IO.FileInfo]$File)

    $raw = [System.IO.File]::ReadAllText($File.FullName, [System.Text.Encoding]::UTF8)
    $normalized = $raw -replace "`r`n", "`n"
    if (-not $normalized.StartsWith("---`n")) {
        throw "Spec sheet '$($File.Name)' is missing opening YAML frontmatter '---'."
    }
    $endIdx = $normalized.IndexOf("`n---`n", 4)
    if ($endIdx -lt 0) {
        throw "Spec sheet '$($File.Name)' is missing closing YAML frontmatter '---'."
    }

    $yamlBlock = $normalized.Substring(4, $endIdx - 4)
    $markdownBody = $normalized.Substring($endIdx + 5).Trim()

    $meta = @{}
    foreach ($line in ($yamlBlock -split "`n")) {
        $trimmed = $line.Trim()
        if (-not $trimmed) { continue }
        $colonIdx = $trimmed.IndexOf(':')
        if ($colonIdx -lt 1) {
            throw "Spec sheet '$($File.Name)' has invalid frontmatter line: '$trimmed'."
        }
        $k = $trimmed.Substring(0, $colonIdx).Trim()
        $v = $trimmed.Substring($colonIdx + 1).Trim()
        $meta[$k] = $v
    }

    foreach ($reqKey in $RequiredMetaKeys) {
        if (-not $meta.ContainsKey($reqKey) -or [string]::IsNullOrWhiteSpace($meta[$reqKey])) {
            throw "Spec sheet '$($File.Name)' is missing required frontmatter key '$reqKey'."
        }
    }

    $statusVal = $meta['status']
    if ($AllowedStatuses -notcontains $statusVal) {
        throw "Spec sheet '$($File.Name)' has invalid status '$statusVal'. Allowed: $($AllowedStatuses -join ', ')."
    }

    foreach ($heading in $RequiredHeadings) {
        if ($markdownBody -notmatch "(?m)^$([regex]::Escape($heading))\s*$") {
            throw "Spec sheet '$($File.Name)' is missing required section '$heading'."
        }
    }

    $labelsList = @()
    foreach ($lbl in ($meta['labels'] -split ',')) {
        $clean = $lbl.Trim()
        if ($clean) { $labelsList += $clean }
    }
    if ($labelsList.Count -eq 0) {
        throw "Spec sheet '$($File.Name)' must specify at least one label."
    }

    $targetState = 'open'
    if ($statusVal -eq 'Done') {
        $targetState = 'closed'
    }

    $sourceRef = '-'
    if ($meta.ContainsKey('source_ref') -and $meta['source_ref']) { $sourceRef = $meta['source_ref'] }
    $commitsRef = '-'
    if ($meta.ContainsKey('commits') -and $meta['commits']) { $commitsRef = $meta['commits'] }
    $validationRef = '-'
    if ($meta.ContainsKey('validation') -and $meta['validation']) { $validationRef = $meta['validation'] }

    $issueTitle = "[$($meta['id'])] $($meta['title'])"
    $headerLines = @(
        "| Field | Value |",
        "|---|---|",
        "| Spec File | ``docs/specs/$($File.Name)`` |",
        "| Repo | ``$($meta['repo'])`` |",
        "| Milestone | ``$($meta['milestone'])`` |",
        "| Spec Status | ``$statusVal`` |",
        "| Source Ref | $sourceRef |",
        "| Commits | ``$commitsRef`` |",
        "| Validation | ``$validationRef`` |",
        "",
        $markdownBody
    )
    $issueBody = $headerLines -join "`n"

    return [PSCustomObject]@{
        Id            = $meta['id']
        Title         = $meta['title']
        IssueTitle    = $issueTitle
        FileName      = $File.Name
        TargetRepo    = $meta['repo']
        Milestone     = $meta['milestone']
        Status        = $statusVal
        TargetState   = $targetState
        ProjectStatus = (Get-ProjectStatusName -SpecStatus $statusVal)
        Labels        = $labelsList
        Body          = $issueBody
    }
}

if (-not (Test-Path -LiteralPath $SpecsDir)) {
    throw "Specs directory not found: $SpecsDir"
}

$specFiles = @(Get-ChildItem -LiteralPath $SpecsDir -Filter '*.md' | Where-Object { $_.Name -ne 'README.md' } | Sort-Object Name)
if ($specFiles.Count -eq 0) {
    throw "No atomic spec sheets found in $SpecsDir."
}

$specs = @()
$seenIds = @{}
foreach ($f in $specFiles) {
    $parsed = Parse-SpecSheet -File $f
    if ($seenIds.ContainsKey($parsed.Id)) {
        throw "Duplicate spec ID '$($parsed.Id)' found in '$($f.Name)' and '$($seenIds[$parsed.Id])'."
    }
    $seenIds[$parsed.Id] = $f.Name
    $specs += $parsed
}

if ($DryRun) {
    Write-Host "[DRY-RUN] Validated $($specs.Count) atomic spec sheets from $SpecsDir -> Repo: $Repo (Project #$ProjectNumber '$ProjectTitle')"
    foreach ($s in $specs) {
        $lblJoined = $s.Labels -join ','
        Write-Host (" - {0} | state={1} | board={2} | milestone={3} | labels=[{4}]" -f $s.IssueTitle, $s.TargetState, $s.ProjectStatus, $s.Milestone, $lblJoined)
    }
    exit 0
}

& gh auth status 2>&1 | Out-Null
if ($LASTEXITCODE -ne 0) {
    throw "GitHub CLI is not authenticated. Run: gh auth login -h github.com -s project,repo"
}

# 1. Ensure all labels exist in target repository
$uniqueLabels = @{}
$uniqueMilestones = @{}
foreach ($s in $specs) {
    foreach ($l in $s.Labels) { $uniqueLabels[$l] = $true }
    $uniqueMilestones[$s.Milestone] = $true
}

foreach ($lbl in ($uniqueLabels.Keys | Sort-Object)) {
    & gh label create $lbl --repo $Repo --force 2>&1 | Out-Null
    if ($LASTEXITCODE -ne 0) {
        Write-Warning "Could not ensure label '$lbl' on $Repo."
    }
}

# 2. Ensure all milestones exist in target repository
$existingMilestonesRaw = & gh api "repos/$Repo/milestones?state=all&per_page=100" 2>&1
if ($LASTEXITCODE -ne 0) {
    throw "Failed to list milestones on $Repo."
}
$existingMilestones = @()
if ($existingMilestonesRaw) {
    $existingMilestones = $existingMilestonesRaw | ConvertFrom-Json
}
$milestoneByTitle = @{}
foreach ($m in $existingMilestones) {
    $milestoneByTitle[$m.title] = $m.number
}
foreach ($msTitle in ($uniqueMilestones.Keys | Sort-Object)) {
    if (-not $milestoneByTitle.ContainsKey($msTitle)) {
        Write-Host "Creating milestone: $msTitle"
        $createdMsRaw = & gh api "repos/$Repo/milestones" --method POST -f "title=$msTitle"
        if ($LASTEXITCODE -ne 0) {
            throw "Failed to create milestone '$msTitle' on $Repo."
        }
        $createdMs = $createdMsRaw | ConvertFrom-Json
        $milestoneByTitle[$msTitle] = $createdMs.number
    }
}

# 3. Fetch existing issues and index by leading [<ID>] prefix and exact title
$existingRaw = & gh issue list --repo $Repo --state all --limit 500 --json number,title,url,state
if ($LASTEXITCODE -ne 0) {
    throw "Failed to list issues from $Repo."
}
$existingIssues = @()
if ($existingRaw) {
    $existingIssues = $existingRaw | ConvertFrom-Json
}
$byIdPrefix = @{}
$byExactTitle = @{}
foreach ($ex in $existingIssues) {
    $byExactTitle[$ex.title] = $ex
    if ($ex.title -match '^\[([A-Za-z0-9-]+)\]\s+') {
        $byIdPrefix[$Matches[1]] = $ex
    }
}

$syncedItems = @()
$utf8NoBom = New-Object System.Text.UTF8Encoding($false)
foreach ($s in $specs) {
    $existing = $null
    if ($byIdPrefix.ContainsKey($s.Id)) {
        $existing = $byIdPrefix[$s.Id]
    } elseif ($byExactTitle.ContainsKey($s.IssueTitle)) {
        $existing = $byExactTitle[$s.IssueTitle]
    }

    $tmpBodyFile = [System.IO.Path]::GetTempFileName()
    try {
        [System.IO.File]::WriteAllText($tmpBodyFile, $s.Body, $utf8NoBom)
        $issueUrl = $null
        $currentState = 'OPEN'

        if (-not $existing) {
            Write-Host "Creating issue: $($s.IssueTitle)"
            $createArgs = @('issue', 'create', '--repo', $Repo, '--title', $s.IssueTitle, '--body-file', $tmpBodyFile, '--milestone', $s.Milestone)
            foreach ($lbl in $s.Labels) {
                $createArgs += @('--label', $lbl)
            }
            $createdOut = & gh @createArgs
            if ($LASTEXITCODE -ne 0) {
                throw "Failed to create issue: $($s.IssueTitle)"
            }
            $issueUrl = ($createdOut | Select-Object -Last 1).Trim()
        } else {
            $issueUrl = $existing.url
            $currentState = $existing.state
            Write-Host "Updating issue #$($existing.number): $($s.IssueTitle)"
            $editArgs = @('issue', 'edit', [string]$existing.number, '--repo', $Repo, '--title', $s.IssueTitle, '--body-file', $tmpBodyFile, '--milestone', $s.Milestone)
            foreach ($lbl in $s.Labels) {
                $editArgs += @('--add-label', $lbl)
            }
            & gh @editArgs | Out-Null
            if ($LASTEXITCODE -ne 0) {
                throw "Failed to update issue #$($existing.number): $($s.IssueTitle)"
            }
        }

        if ($s.TargetState -eq 'closed' -and $currentState -ne 'CLOSED') {
            & gh issue close $issueUrl --repo $Repo | Out-Null
        } elseif ($s.TargetState -eq 'open' -and $currentState -eq 'CLOSED') {
            & gh issue reopen $issueUrl --repo $Repo | Out-Null
        }

        $syncedItems += [PSCustomObject]@{
            Spec = $s
            Url  = $issueUrl
        }
    }
    finally {
        if (Test-Path -LiteralPath $tmpBodyFile) {
            Remove-Item -LiteralPath $tmpBodyFile -Force -ErrorAction SilentlyContinue
        }
    }
}

# 4. Sync issues into GitHub Projects v2 and update Status field
if (-not $SkipProject) {
    if ($ProjectNumber -le 0) {
        $projListRaw = & gh project list --owner $Owner --limit 50 --format json
        if ($LASTEXITCODE -ne 0) {
            throw "Failed to list GitHub Projects for $Owner. Ensure 'project' scope: gh auth refresh -h github.com -s project"
        }
        $projListObj = $projListRaw | ConvertFrom-Json
        $matched = $null
        if ($projListObj.projects) {
            foreach ($p in $projListObj.projects) {
                if ($p.title -ieq $ProjectTitle) {
                    $matched = $p
                    break
                }
            }
        }
        if ($matched) {
            $ProjectNumber = [int]$matched.number
        } else {
            Write-Host "Creating GitHub Project '$ProjectTitle' for $Owner..."
            $createdProjRaw = & gh project create --owner $Owner --title $ProjectTitle --format json
            if ($LASTEXITCODE -ne 0) {
                throw "Failed to create GitHub Project '$ProjectTitle'."
            }
            $createdProj = $createdProjRaw | ConvertFrom-Json
            $ProjectNumber = [int]$createdProj.number
        }
    }

    $projViewRaw = & gh project view $ProjectNumber --owner $Owner --format json
    if ($LASTEXITCODE -ne 0) {
        throw "Failed to view GitHub Project #$ProjectNumber."
    }
    $projView = $projViewRaw | ConvertFrom-Json
    $projectId = $projView.id

    $fieldsRaw = & gh project field-list $ProjectNumber --owner $Owner --format json
    if ($LASTEXITCODE -ne 0) {
        throw "Failed to list fields for GitHub Project #$ProjectNumber."
    }
    $fieldsObj = $fieldsRaw | ConvertFrom-Json
    $statusFieldId = $null
    $statusOptionByName = @{}
    if ($fieldsObj.fields) {
        foreach ($fld in $fieldsObj.fields) {
            if ($fld.name -eq 'Status') {
                $statusFieldId = $fld.id
                if ($fld.options) {
                    foreach ($opt in $fld.options) {
                        $statusOptionByName[$opt.name.ToLowerInvariant()] = $opt.id
                    }
                }
                break
            }
        }
    }

    $itemsRaw = & gh project item-list $ProjectNumber --owner $Owner --limit 500 --format json
    if ($LASTEXITCODE -ne 0) {
        throw "Failed to list items for GitHub Project #$ProjectNumber."
    }
    $itemsObj = $itemsRaw | ConvertFrom-Json
    $itemByUrl = @{}
    if ($itemsObj.items) {
        foreach ($it in $itemsObj.items) {
            if ($it.content -and $it.content.url) {
                $itemByUrl[$it.content.url] = $it.id
            }
        }
    }

    foreach ($entry in $syncedItems) {
        $url = $entry.Url
        if (-not $url) { continue }
        $itemId = $itemByUrl[$url]
        if (-not $itemId) {
            $addedRaw = & gh project item-add $ProjectNumber --owner $Owner --url $url --format json
            if ($LASTEXITCODE -ne 0) {
                Write-Warning "Failed to add $url to Project #$ProjectNumber."
                continue
            }
            $addedObj = $addedRaw | ConvertFrom-Json
            $itemId = $addedObj.id
        }

        if ($itemId -and $statusFieldId) {
            $optKey = $entry.Spec.ProjectStatus.ToLowerInvariant()
            if ($statusOptionByName.ContainsKey($optKey)) {
                $optId = $statusOptionByName[$optKey]
                & gh project item-edit --project-id $projectId --id $itemId --field-id $statusFieldId --single-select-option-id $optId | Out-Null
            }
        }
    }
    Write-Host "Synced $($syncedItems.Count) spec sheets to GitHub Project #$ProjectNumber ('$ProjectTitle')."
} else {
    Write-Host "Synced $($syncedItems.Count) spec-sheet issues to $Repo (-SkipProject set)."
}
