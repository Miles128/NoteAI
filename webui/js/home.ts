(function() { 'use strict';

var _lastPending: PendingPayload | null = null;
var _refreshTimer: number | null = null;
var _activitySeq = 0;
var _docBound = false;

var PENDING_NOTE_ORDER = [
    'topic',
    'cascade_fail',
    'convert_fail',
    'semantic_materialize_fail',
    'lint',
    'merge_candidate',
    'topic_merge_candidate',
    'entity_quality',
    'ingest'
];

function esc(text: unknown) {
    return window.escapeHtml ? window.escapeHtml(String(text || '')) : String(text || '');
}

function setText(id: string, text: string | number) {
    var el = document.getElementById(id);
    if (el) el.textContent = String(text);
}

function setFlow(stage: string, state: string, text: string) {
    var node = document.querySelector('[data-home-stage="' + stage + '"]') as HTMLElement | null;
    var label = document.getElementById('home-flow-' + stage);
    if (node) node.dataset.state = state || 'ready';
    if (label) label.textContent = text || '';
}

function findLatestJob(jobs: JobInfo[], predicate: (job: JobInfo) => boolean): JobInfo | null {
    for (var i = 0; i < jobs.length; i++) {
        if (predicate(jobs[i])) return jobs[i];
    }
    return null;
}

function toPercent(value: unknown): number {
    var n = Number(value);
    if (!isFinite(n)) n = 0;
    n = Math.max(0, Math.min(1, n));
    return Math.round(n * 100);
}

function ingestFlowStage(stage: string): string {
    switch (stage) {
        case 'compile':
        case 'classify':
        case 'semantic':
            return 'classify';
        case 'cascade':
            return 'survey';
        case 'index':
        case 'crossref':
        case 'lint':
        case 'sync':
            return 'index';
        default:
            // rules / convert 属于入库阶段
            return 'ingest';
    }
}

function countFiles(nodes: WorkspaceTreeNode[] | null | undefined): number {
    var count = 0;
    (nodes || []).forEach(function(node: WorkspaceTreeNode) {
        if (node.type === 'file' && node.name && node.name.toLowerCase().endsWith('.md')) count++;
        if (node.children) count += countFiles(node.children);
    });
    return count;
}

function countTopics(nodes: WorkspaceTreeNode[] | null | undefined): number {
    var count = 0;
    (nodes || []).forEach(function(node: WorkspaceTreeNode) {
        if (node.type === 'folder' && node.path && node.path.indexOf('Notes/') === 0) count++;
        if (node.children) count += countTopics(node.children);
    });
    return count;
}

function summarizePending(result: PendingPayload | null | undefined): PendingSummary {
    // collect_pending_items 已经把 lint / 转换 / 综述失败等都合进 items，直接按 items 统计即可，
    // 避免与 pending_summary 的旧口径不一致或重复计数。
    var items = (result && Array.isArray(result.items)) ? result.items : [];
    function countType(type: string): number {
        return items.filter(function(x: PendingItem) {
            return x && (x.type === type || x.kind === type);
        }).length;
    }
    return {
        count: items.length,
        topics: countType('topic'),
        cascade: countType('cascade_fail'),
        convert: countType('convert_fail'),
        lint: countType('lint')
    };
}

function pendingTypeCounts(pending: PendingPayload | null | undefined, summary: PendingSummary | null | undefined): Record<string, number> {
    var counts: Record<string, number> = {};
    var items = (pending && Array.isArray(pending.items)) ? pending.items : [];
    var hasItems = false;
    items.forEach(function(item: PendingItem) {
        var type = String(item && (item.type || item.kind) || '');
        if (!type) return;
        hasItems = true;
        counts[type] = (counts[type] || 0) + 1;
    });
    if (!hasItems && summary) {
        if (summary.topics) counts.topic = summary.topics;
        if (summary.cascade) counts.cascade_fail = summary.cascade;
        if (summary.convert) counts.convert_fail = summary.convert;
        if (summary.lint) counts.lint = summary.lint;
    }
    return counts;
}

function pendingTypeLabel(type: string): string | null {
    switch (type) {
        case 'topic': return window.t('home.pendingTypes.topic');
        case 'lint': return window.t('home.pendingTypes.lint');
        case 'cascade_fail': return window.t('home.pendingTypes.cascade');
        case 'convert_fail': return window.t('home.pendingTypes.convert');
        case 'semantic_materialize_fail': return window.t('home.pendingTypes.semantic');
        case 'entity_quality': return window.t('home.pendingTypes.entity');
        case 'merge_candidate': return window.t('home.pendingTypes.merge');
        case 'topic_merge_candidate': return window.t('home.pendingTypes.topicMerge');
        case 'ingest': return window.t('home.pendingTypes.ingest');
        default: return null;
    }
}

function pendingBreakdown(counts: Record<string, number>): string {
    var parts: string[] = [];
    PENDING_NOTE_ORDER.forEach(function(type: string) {
        var n = counts[type] || 0;
        if (!n) return;
        var label = pendingTypeLabel(type);
        if (label) parts.push(label + ' ' + n);
    });
    return parts.join(' · ');
}

function renderPendingMetric(summary: PendingSummary | null, counts: Record<string, number>) {
    var count = summary ? (summary.count || 0) : 0;
    setText('home-vital-pending', count);
    var metric = document.getElementById('home-metric-pending');
    if (metric) metric.classList.toggle('is-warning', count > 0);
    var breakdown = count > 0 ? pendingBreakdown(counts) : '';
    var note = document.getElementById('home-metric-pending-note');
    if (note) {
        note.textContent = breakdown;
        note.title = breakdown;
        note.classList.toggle('is-visible', !!breakdown);
    }
    if (metric) {
        if (breakdown) metric.title = breakdown;
        else metric.removeAttribute('title');
    }
}

function _relativeLocale(): string {
    var lang = document.documentElement.lang || 'zh-CN';
    return lang === 'en' ? 'en' : 'zh-CN';
}

function _relativeTime(locale: string, amount: number, unit: 'minute' | 'hour' | 'day'): string {
    var n = Math.max(1, Math.round(amount));
    try {
        if (typeof Intl !== 'undefined' && Intl.RelativeTimeFormat) {
            return new Intl.RelativeTimeFormat(locale, { numeric: 'always' }).format(-n, unit);
        }
    } catch (e) { /* fall through */ }
    if (locale === 'zh-CN') {
        var unitZh = unit === 'minute' ? '分钟' : (unit === 'hour' ? '小时' : '天');
        return n + ' ' + unitZh + '前';
    }
    return n + ' ' + unit + (n === 1 ? '' : 's') + ' ago';
}

function formatRelativeTime(value: number | string | null | undefined): string {
    if (value == null || value === '') return '';
    var ts = typeof value === 'number' ? value : Number(value);
    if (!isFinite(ts) || ts <= 0) return '';
    var diffSec = Date.now() / 1000 - ts;
    if (diffSec < 60) return window.t('home.timeJustNow');
    var locale = _relativeLocale();
    if (diffSec < 3600) return _relativeTime(locale, diffSec / 60, 'minute');
    if (diffSec < 86400) return _relativeTime(locale, diffSec / 3600, 'hour');
    if (diffSec < 86400 * 30) return _relativeTime(locale, diffSec / 86400, 'day');
    try {
        return new Date(ts * 1000).toLocaleDateString(locale, { year: 'numeric', month: 'short', day: 'numeric' });
    } catch (e) {
        return '';
    }
}

function indexNeedsRepair(indexStatus: RagIndexStatus | null | undefined): boolean {
    return !!(indexStatus && indexStatus.success && indexStatus.enabled
        && (indexStatus.needs_rebuild || indexStatus.repair_required || !indexStatus.built));
}

function renderFlow(ingestStatus: IngestStatus, jobs: JobInfo[], indexStatus: RagIndexStatus | null | undefined, updatePlan: UpdatePlan | null | undefined, summary: PendingSummary | null) {
    var list = jobs || [];
    var ingestRunningJob = findLatestJob(list, function(job: JobInfo) {
        return job.status === 'running' && (job.kind === 'ingest' || job.kind === 'conversion');
    });
    var ingestLatestJob = findLatestJob(list, function(job: JobInfo) {
        return job.kind === 'ingest' || job.kind === 'conversion';
    });
    var surveyRunningJob = findLatestJob(list, function(job: JobInfo) {
        return job.status === 'running' && (job.kind === 'survey' || job.id === 'ingest_cascade_surveys');
    });
    var surveyLatestJob = findLatestJob(list, function(job: JobInfo) {
        return job.kind === 'survey' || job.id === 'ingest_cascade_surveys';
    });
    var indexRunningJob = findLatestJob(list, function(job: JobInfo) {
        return job.status === 'running' && (job.kind === 'rag_index' || job.id === 'rag-index-progress');
    });
    var indexLatestJob = findLatestJob(list, function(job: JobInfo) {
        return job.kind === 'rag_index' || job.id === 'rag-index-progress';
    });

    var ingestActive = !!(ingestStatus && ingestStatus.running);
    var activeStage = ingestActive ? ingestFlowStage(String((ingestStatus && ingestStatus.stage) || '')) : '';
    var activePercent = toPercent(ingestStatus && ingestStatus.progress);
    var failedText = window.t('home.flow.failed');
    var reviewText = window.t('home.flow.needsReview');
    var pendingTopics = summary ? (summary.topics || 0) : 0;
    var pendingCascade = summary ? (summary.cascade || 0) : 0;

    // 入库：待续跑 / 失败优先于运行；运行中的各阶段进度由 ingest_state 推进。
    var ingestState = 'ready';
    var ingestText = '';
    var ingestRunning = !!ingestRunningJob || ingestActive;
    if (ingestLatestJob && ingestLatestJob.status === 'failed') {
        ingestState = 'failed';
        ingestText = failedText;
    } else if (ingestStatus && ingestStatus.needs_resume) {
        ingestState = 'warning';
        ingestText = window.t('home.flow.needsResume');
    } else if (ingestRunning && (activeStage === 'ingest' || !activeStage)) {
        ingestState = 'running';
        var ingestPercent = ingestActive ? activePercent : toPercent(ingestRunningJob && ingestRunningJob.progress);
        ingestText = window.t('home.flow.runningPercent', { percent: ingestPercent });
    } else if (updatePlan && updatePlan.action === 'start' && !ingestRunning) {
        ingestState = 'warning';
        ingestText = window.t('home.flow.pendingOrganize');
    }
    setFlow('ingest', ingestState, ingestText);

    // 分类：待处理主题优先于运行中；其余分类/检查类待办由收件箱承载，不在此展开。
    var classifyState = 'ready';
    var classifyText = '';
    if (pendingTopics > 0) {
        classifyState = 'warning';
        classifyText = reviewText;
    } else if (ingestActive && activeStage === 'classify') {
        classifyState = 'running';
        classifyText = window.t('home.flow.runningPercent', { percent: activePercent });
    }
    setFlow('classify', classifyState, classifyText);

    // 综述：cascade 失败用 failed 色但文案为「需处理」；待处理优先于运行中。
    var surveyState = 'ready';
    var surveyText = '';
    var surveyFailed = pendingCascade > 0 || !!(surveyLatestJob && surveyLatestJob.status === 'failed');
    if (surveyFailed) {
        surveyState = 'failed';
        surveyText = reviewText;
    } else if (surveyRunningJob) {
        surveyState = 'running';
        surveyText = window.t('home.flow.runningPercent', { percent: toPercent(surveyRunningJob.progress) });
    } else if (ingestActive && activeStage === 'survey') {
        surveyState = 'running';
        surveyText = window.t('home.flow.runningPercent', { percent: activePercent });
    }
    setFlow('survey', surveyState, surveyText);

    // 索引：运行中的重建优先于历史 needs_rebuild，失败优先于运行中。
    var indexState = 'ready';
    var indexText = '';
    if (indexLatestJob && indexLatestJob.status === 'failed') {
        indexState = 'failed';
        indexText = failedText;
    } else if (indexRunningJob) {
        indexState = 'running';
        indexText = window.t('home.flow.runningPercent', { percent: toPercent(indexRunningJob.progress) });
    } else if (ingestActive && activeStage === 'index') {
        indexState = 'running';
        indexText = window.t('home.flow.runningPercent', { percent: activePercent });
    } else if (indexNeedsRepair(indexStatus)) {
        indexState = 'warning';
        indexText = window.t('home.flow.needsRebuild');
    }
    setFlow('index', indexState, indexText);
}

function setCommand(command: HomeCommand) {
    var cmd = command || ({} as HomeCommand);
    setText('home-command-title', window.t(cmd.titleKey || 'home.commandTitle', cmd.params || {}));
    setText('home-command-desc', cmd.descKey ? window.t(cmd.descKey, cmd.params || {}) : '');
    var dot = document.getElementById('home-hero-dot');
    if (dot) dot.dataset.tone = cmd.tone || 'ok';
    var btn = document.getElementById('home-command-action-btn') as HTMLButtonElement | null;
    if (!btn) return;
    btn.dataset.homeAction = cmd.action || 'check';
    btn.disabled = cmd.action === 'running';
    var actionText = window.t(cmd.actionTextKey || 'home.checkUpdates');
    var label = document.getElementById('home-command-action-label');
    if (label) label.textContent = actionText;
    else btn.textContent = actionText;
}

function command(titleKey: string, descKey: string, params?: Record<string, string | number>, action?: string, actionTextKey?: string, tone?: HomeCommand['tone']): HomeCommand {
    return {
        titleKey: titleKey,
        descKey: descKey,
        params: params || {},
        action: action || 'check',
        actionTextKey: actionTextKey || 'home.checkUpdates',
        tone: tone || 'ok'
    };
}

function deriveRecommendation(summary: PendingSummary | null, ingestStatus: IngestStatus | null, jobs: JobInfo[] | null, updatePlan: UpdatePlan | null | undefined, indexStatus: RagIndexStatus | null | undefined): HomeCommand {
    // 只把真正“更新知识库”的任务算进横幅；巡检/维护类后台任务不打扰用户。
    var running = (jobs || []).filter(function(job: JobInfo) {
        return job.status === 'running'
            && (job.kind === 'ingest' || job.kind === 'conversion' || job.kind === 'rag_index');
    });
    var runningCount = running.length;
    if (runningCount > 0) {
        return command('home.commandTitleRunning', 'home.commandDescRunning', { count: runningCount }, 'running', 'home.actionRunning', 'running');
    }
    if (summary && summary.count > 0) {
        return command('home.commandTitleAttention', 'home.commandDescAttention', { count: summary.count }, 'pending', 'home.actionOpenPending', 'warning');
    }
    if (ingestStatus && ingestStatus.needs_resume) {
        return command('home.commandTitleResume', 'home.commandDescResume', {}, 'organize', 'home.actionResume', 'warning');
    }
    if (updatePlan && updatePlan.action === 'start') {
        return command('home.commandTitleUpdateFound', 'home.commandDescUpdateFound', {}, 'organize', 'home.actionOrganize', 'warning');
    }
    if (indexNeedsRepair(indexStatus)) {
        return command('home.commandTitleIndexMissing', 'home.commandDescIndexMissing', {}, 'rebuild_index', 'home.actionRebuildIndex', 'warning');
    }
    var when = formatRelativeTime(ingestStatus && ingestStatus.last_complete_at);
    if (when) {
        return command('home.commandTitle', 'home.commandDescCalm', { when: when }, 'check', 'home.checkUpdates', 'ok');
    }
    return command('home.commandTitle', 'home.commandDescCalmNoTime', {}, 'check', 'home.checkUpdates', 'ok');
}

function runRecommendedAction() {
    var btn = document.getElementById('home-command-action-btn');
    var action = btn && btn.dataset.homeAction || 'check';
    if (action === 'pending') {
        if (typeof window.togglePendingView === 'function') window.togglePendingView();
        return;
    }
    if (action === 'organize' || action === 'check') {
        checkUpdates();
        return;
    }
    if (action === 'rebuild_index') {
        if (window.api && window.api.ragRebuildIndex) {
            window.api.ragRebuildIndex().then(function() {
                scheduleRefresh();
            }).catch(function(err: unknown) {
                var message = err instanceof Error ? err.message : String(err);
                console.warn('[Home] rebuild index failed:', err);
                if (window.updateStatus) {
                    window.updateStatus(window.t('assistant.indexRequestFailed', { message: message }));
                }
            });
        }
        return;
    }
    refresh();
}

function activityKind(changeKind: string | undefined): { cls: string; text: string } {
    switch (changeKind) {
        case 'added':
            return { cls: 'gained', text: window.t('home.activity.gained') };
        case 'updated':
            return { cls: 'corrected', text: window.t('home.activity.corrected') };
        case 'invalidated':
            return { cls: 'doubted', text: window.t('home.activity.doubted') };
        case 'removed':
        case 'deactivated':
            return { cls: 'removed', text: window.t('home.activity.removed') };
        default: {
            var fallback = String(changeKind || '');
            var key = fallback ? 'semantic.changes.' + fallback : '';
            var translated = key ? window.t(key) : '';
            if (!translated || translated === key) translated = fallback || window.t('home.activity.removed');
            return { cls: 'neutral', text: translated };
        }
    }
}

function renderActivityItems(result: SemanticChangesResult) {
    var body = document.getElementById('home-activity-body');
    if (!body) return;
    var items = (result && result.success && Array.isArray(result.items)) ? result.items : [];
    if (!items.length) {
        body.innerHTML = '<div class="home-empty">' + esc(window.t('home.activityEmpty')) + '</div>';
        return;
    }
    var rows = items.slice(0, 5).map(function(item: SemanticChangeItem) {
        var kind = activityKind(item.change_kind);
        var label = esc(item.label || item.object_id || '');
        var title = kind.text;
        if (item.source_path) {
            title += ' · ' + window.t('home.activitySource', { path: item.source_path });
        }
        return '<div class="home-activity-row kind-' + kind.cls + '" role="listitem" tabindex="0" title="' + esc(title) + '">' +
            '<i class="home-activity-dot" aria-hidden="true"></i>' +
            '<span class="home-activity-label">' + label + '</span>' +
            '<span class="home-activity-kind">' + esc(kind.text) + '</span>' +
            '</div>';
    }).join('');
    body.innerHTML = '<div class="home-activity-list" role="list">' + rows + '</div>';
}

function renderMetricChanges(result: SemanticChangesResult) {
    var total = result && typeof result.total === 'number' ? result.total : 0;
    setText('home-stat-changes', total);
    var sums = { added: 0, updated: 0, invalidated: 0, removed: 0 };
    (result && Array.isArray(result.counts) ? result.counts : []).forEach(function(row: SemanticChangeCount) {
        var n = Number(row && row.count || 0);
        if (!isFinite(n)) return;
        var kind = String(row && row.change_kind || '');
        if (kind === 'added') sums.added += n;
        else if (kind === 'updated') sums.updated += n;
        else if (kind === 'invalidated') sums.invalidated += n;
        else if (kind === 'removed' || kind === 'deactivated') sums.removed += n;
    });
    var metric = document.getElementById('home-metric-changes');
    if (metric) {
        metric.title = window.t('home.changesSummary', {
            added: sums.added,
            updated: sums.updated,
            invalidated: sums.invalidated,
            removed: sums.removed
        });
    }
}

function updateActivityAll(total: number) {
    var btn = document.getElementById('home-activity-all-btn');
    var label = document.getElementById('home-activity-all-label');
    if (!btn || !label) return;
    btn.hidden = !(total > 5);
    label.textContent = window.t('home.activityViewAllCount', { count: total });
}

function loadActivity() {
    if (!window.api || !window.api.getSemanticChanges) return;
    var seq = ++_activitySeq;
    window.api.getSemanticChanges({ days: 7, limit: 5 }).then(function(result: SemanticChangesResult) {
        if (seq !== _activitySeq) return;
        if (result && result.success) {
            renderMetricChanges(result);
            updateActivityAll(Number(result.total) || 0);
        }
        renderActivityItems(result || { success: false });
    }).catch(function() {});
}

function renderDashboardStatus(status: DashboardStatus) {
    var pending = status.pending || _lastPending || {};
    // 统一收件箱快照的 items 是单一事实源；只有缺失 items 时才回退后端摘要。
    var summary = Array.isArray(pending.items)
        ? summarizePending(pending)
        : (status.pending_summary || summarizePending(pending || {}));
    var jobs = status.jobs || [];
    var ingestStatus = status.ingest || {};
    var stats = status.stats || {};
    var indexStatus = status.index || null;
    _lastPending = status.pending || _lastPending || {};
    if (window.JobCenterModule && window.JobCenterModule.replaceJobs) {
        window.JobCenterModule.replaceJobs(jobs);
    }

    setText('home-stat-notes', stats.notes || 0);
    setText('home-stat-topics', stats.topics || 0);
    var counts = pendingTypeCounts(pending, summary);
    renderPendingMetric(summary, counts);
    setCommand(deriveRecommendation(summary, ingestStatus, jobs, status.update_plan, indexStatus));
    renderFlow(ingestStatus, jobs, indexStatus, status.update_plan, summary);
    loadActivity();
}

function refreshFallback() {
    var tree = window.AppState && window.AppState.lastFileTreeData ? window.AppState.lastFileTreeData : [];
    setText('home-stat-notes', countFiles(tree));
    setText('home-stat-topics', countTopics(tree));

    var pendingP = (window.api && window.api.getAllPending) ? window.api.getAllPending() : Promise.resolve(_lastPending || {});
    var ingestP = (window.api && window.api.getIngestStatus) ? window.api.getIngestStatus() : Promise.resolve({});
    var jobsP = window.JobCenterModule && window.JobCenterModule.refresh
        ? window.JobCenterModule.refresh({ include_finished: true, limit: 50 })
        : Promise.resolve([]);
    var updatePlanP = (window.api && window.api.checkIngestUpdates)
        ? window.api.checkIngestUpdates().catch(function() { return null; })
        : Promise.resolve(null);
    var indexP = (window.api && window.api.ragIndexStatus)
        ? window.api.ragIndexStatus().catch(function() { return null; })
        : Promise.resolve(null);

    return Promise.all([pendingP, ingestP, jobsP, updatePlanP, indexP]).then(function(results) {
        renderDashboardStatus({
            stats: { notes: countFiles(tree), topics: countTopics(tree) },
            pending: results[0] || {},
            pending_summary: summarizePending(results[0] || {}),
            ingest: results[1] || {},
            jobs: results[2] || [],
            update_plan: results[3],
            index: results[4]
        });
    });
}

var _refreshPromise: Promise<unknown> | null = null;

function _refreshOnce(): Promise<unknown> {
    if (!window.api || !window.api.getDashboardStatus) {
        return refreshFallback().catch(function(err) {
            console.warn('[Home] refresh failed:', err);
        });
    }
    return window.api.getDashboardStatus().then(function(status: DashboardStatus) {
        if (!status || !status.success) return refreshFallback();
        renderDashboardStatus(status);
    }).catch(function(err) {
        console.warn('[Home] refresh failed:', err);
        return refreshFallback();
    });
}

function refresh() {
    if (_refreshPromise) return _refreshPromise;
    _refreshPromise = Promise.resolve(_refreshOnce()).finally(function() {
        _refreshPromise = null;
    });
    return _refreshPromise;
}

async function checkUpdates() {
    setCommand(command('home.commandTitleChecking', 'home.commandDescChecking', {}, 'running', 'home.actionRunning', 'running'));
    try {
        var plan: UpdatePlan = window.api && window.api.checkIngestUpdates
            ? await window.api.checkIngestUpdates() as UpdatePlan
            : { success: true, action: 'start', mode: 'incremental', file_paths: [] };
        if (!plan || !plan.success) {
            setCommand(command('home.commandTitleCheckFailed', 'home.commandDescCheckFailed', { message: (plan && plan.message) || window.t('common.unknownError') }, 'check', 'home.checkUpdates', 'warning'));
            return plan;
        }
        if (plan.action !== 'start') {
            await refresh();
            setCommand(command('home.commandTitleUpToDate', 'home.commandDescUpToDate', {}, 'check', 'home.checkUpdates', 'ok'));
            return plan;
        }
        setCommand(command('home.commandTitleOrganizing', 'home.commandDescOrganizing', {}, 'running', 'home.actionRunning', 'running'));
        if (window.IngestModule && window.IngestModule.startIngest) {
            await window.IngestModule.startIngest(plan.mode || 'incremental', plan.file_paths || [], { resume: !!plan.resume });
        } else if (window.api && window.api.startIngest) {
            await window.api.startIngest({
                mode: plan.mode || 'incremental',
                file_paths: plan.file_paths || [],
                resume: !!plan.resume
            });
        }
        await refresh();
        return plan;
    } catch (err) {
        var message = err instanceof Error ? err.message : String(err);
        setCommand(command('home.commandTitleCheckFailed', 'home.commandDescCheckFailed', { message: message }, 'check', 'home.checkUpdates', 'warning'));
        return { success: false, message: message };
    }
}

function scheduleRefresh() {
    if (_refreshTimer) clearTimeout(_refreshTimer);
    _refreshTimer = setTimeout(function() {
        _refreshTimer = null;
        refresh();
    }, 100);
}

function show() {
    if (window.BooksModule && window.BooksModule.close) window.BooksModule.close();
    var contentPanel = document.getElementById('content-panel');
    var home = document.getElementById('home-dashboard');
    var graph = document.getElementById('graph-panel');
    var content = document.getElementById('content-area');
    var preview = document.getElementById('preview-panel');
    var pending = document.getElementById('pending-view');
    if (contentPanel) contentPanel.style.display = 'flex';
    if (home) home.style.display = '';
    if (graph) graph.style.display = 'none';
    if (content) content.style.display = 'none';
    if (preview) preview.style.display = 'none';
    if (pending) pending.style.display = 'none';
    refresh();
}

function openSemanticChanges() {
    if (window.SemanticWorkbenchModule && window.SemanticWorkbenchModule.show) {
        window.SemanticWorkbenchModule.show('objects');
    }
}

function init() {
    var refreshBtn = document.getElementById('home-refresh-btn');
    if (refreshBtn && !refreshBtn.dataset.bound) {
        refreshBtn.dataset.bound = '1';
        refreshBtn.addEventListener('click', refresh);
    }
    var actionBtn = document.getElementById('home-command-action-btn');
    if (actionBtn && !actionBtn.dataset.bound) {
        actionBtn.dataset.bound = '1';
        actionBtn.addEventListener('click', runRecommendedAction);
    }
    var allBtn = document.getElementById('home-activity-all-btn');
    if (allBtn && !allBtn.dataset.bound) {
        allBtn.dataset.bound = '1';
        allBtn.addEventListener('click', openSemanticChanges);
    }
    var activityBody = document.getElementById('home-activity-body');
    if (activityBody && !activityBody.dataset.bound) {
        activityBody.dataset.bound = '1';
        activityBody.addEventListener('click', function(e: MouseEvent) {
            var target = e.target as Element | null;
            var row = target && target.closest ? target.closest('.home-activity-row') : null;
            if (row) openSemanticChanges();
        });
        activityBody.addEventListener('keydown', function(e: KeyboardEvent) {
            if (e.key !== 'Enter' && e.key !== ' ') return;
            var target = e.target as Element | null;
            var row = target && target.closest ? target.closest('.home-activity-row') : null;
            if (!row) return;
            e.preventDefault();
            openSemanticChanges();
        });
    }
    if (!_docBound) {
        _docBound = true;
        document.addEventListener('noteai_jobs_changed', scheduleRefresh);
        document.addEventListener('localechange', scheduleRefresh);
    }
    refresh();
}

window.HomeDashboardModule = {
    init: init,
    refresh: refresh,
    show: show,
    checkUpdates: checkUpdates,
    runRecommendedAction: runRecommendedAction,
    deriveRecommendation: deriveRecommendation,
    countFiles: countFiles,
    countTopics: countTopics,
    openSemanticChanges: openSemanticChanges
};

})();
