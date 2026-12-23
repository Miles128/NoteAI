(function() { 'use strict';

var _visible = false;
var _category = 'objects';
var _objectKind = 'entities';
var _items: SemanticWorkbenchItem[] = [];
var _selectedIndex = -1;
var _overview: SemanticWorkbenchOverview = {};
var _promptVersionStatus: SemanticPromptVersionStatus | null = null;
var _loadSeq = 0;
var _detailSeq = 0;
var _searchTimer: number | undefined = undefined;
var _compileTimer: number | undefined = undefined;
var _activeDetail: SemanticObjectDetail | null = null;
var _activeDetailKind: string | null = null;

var _pendingTargetId: string | null = null;
var _suppressAutoSelect = false;
var _degradedHidden = 0;
var _recentAdded: number | null = null;
var _intensity = 'standard';
var _enabledCategories = ['objects', 'quality', 'links'];
var _workbenchEnabled = true;

function esc(value: unknown): string {
    return window.escapeHtml ? window.escapeHtml(String(value == null ? '' : value)) : String(value == null ? '' : value);
}
function t(key: string, vars?: Record<string, string | number>): string { return window.t ? window.t(key, vars) : key; }
function errText(err: unknown): string {
    if (err instanceof Error) return err.message;
    return String(err);
}
function currentTab(): string { return _category === 'objects' ? _objectKind : _category; }
function closestButton(target: Element, selector: string): HTMLButtonElement | null {
    return target.closest(selector) as HTMLButtonElement | null;
}

function isEnabled() {
    // 本地偏好优先（后端不再持久化这三个键）；降级走旧逻辑
    if (window.SettingsSemantic && window.SettingsSemantic.readSemanticWorkbenchPrefs) {
        try {
            return window.SettingsSemantic.readSemanticWorkbenchPrefs().semantic_workbench_enabled !== false;
        } catch (e) { /* fall through */ }
    }
    var ui = window.uiConfig;
    return ui ? ui.semantic_workbench_enabled !== false : _workbenchEnabled;
}

function show(category?: string) {
    if (!isEnabled()) return;
    if (window.AssistantModule && window.AssistantModule.closePage) window.AssistantModule.closePage();
    if (window.BooksModule && window.BooksModule.close) window.BooksModule.close();
    if (category) _category = category;
    _visible = true;
    var notePanel = document.getElementById('note-list-panel');
    if (notePanel) {
        notePanel.classList.remove('collapsed');
        notePanel.style.width = '';
        notePanel.style.minWidth = '';
    }
    var normalList = document.getElementById('note-list-normal');
    var semanticList = document.getElementById('semantic-list-pane');
    if (normalList) normalList.hidden = true;
    if (semanticList) semanticList.hidden = false;
    var contentPanel = document.getElementById('content-panel');
    if (contentPanel) contentPanel.style.display = 'flex';
    ['home-dashboard', 'graph-home-view', 'graph-panel', 'content-area', 'preview-panel', 'pending-view'].forEach(function(id) {
        var el = document.getElementById(id);
        if (el) el.style.display = 'none';
    });
    var detail = document.getElementById('semantic-workbench-detail');
    if (detail) detail.hidden = false;
    document.querySelectorAll('#semantic-categories [data-category]').forEach(function(button) {
        button.classList.toggle('active', (button as HTMLElement).dataset.category === _category);
    });
    var switcher = document.getElementById('semantic-object-switch');
    if (switcher) switcher.style.display = _category === 'objects' ? 'flex' : 'none';
    if (window.ViewMode && window.ViewMode.sync) window.ViewMode.sync();
    if (typeof window._deactivatePendingBtn === 'function') window._deactivatePendingBtn();
    configureStatusFilter();
    loadOverview();
    loadList();
}

function deactivate() {
    if (!_visible) return;
    _visible = false;
    clearTimeout(_compileTimer);
    var normalList = document.getElementById('note-list-normal');
    var semanticList = document.getElementById('semantic-list-pane');
    var detail = document.getElementById('semantic-workbench-detail');
    if (normalList) normalList.hidden = false;
    if (semanticList) semanticList.hidden = true;
    if (detail) detail.hidden = true;
    document.querySelectorAll('#semantic-categories [data-category]').forEach(function(button) {
        button.classList.remove('active');
    });
    var contentPanel = document.getElementById('content-panel');
    var preview = document.getElementById('preview-panel');
    if (window.AppState && window.AppState.selectedFilePath) {
        if (contentPanel) contentPanel.style.display = 'none';
        if (preview) preview.style.display = 'flex';
    } else {
        var home = document.getElementById('home-dashboard');
        if (contentPanel) contentPanel.style.display = 'flex';
        if (preview) preview.style.display = 'none';
        if (home) home.style.display = '';
    }
}

function hide() {
    deactivate();
    if (window.AppState && window.AppState.selectedFilePath) {
        var contentPanel = document.getElementById('content-panel');
        var preview = document.getElementById('preview-panel');
        if (contentPanel) contentPanel.style.display = 'none';
        if (preview) preview.style.display = 'flex';
    } else {
        var home = document.getElementById('home-dashboard');
        if (home) home.style.display = '';
    }
}

function setCategory(category: string) {
    // Clicking the already-active category dismisses the workbench, giving
    // users an explicit way to return to the standard note view.
    if (_visible && _category === category) {
        hide();
        return;
    }
    _category = category;
    _selectedIndex = -1;
    if (!_visible) {
        show(category);
        return;
    }
    document.querySelectorAll('#semantic-categories [data-category]').forEach(function(button) {
        button.classList.toggle('active', (button as HTMLElement).dataset.category === category);
    });
    var switcher = document.getElementById('semantic-object-switch');
    if (switcher) switcher.style.display = category === 'objects' ? 'flex' : 'none';
    configureStatusFilter();
    var search = document.getElementById('semantic-search');
    if (search) (search as HTMLInputElement).value = '';
    loadList();
}

function setObjectKind(kind: string) {
    _objectKind = kind;
    _selectedIndex = -1;
    document.querySelectorAll('#semantic-object-switch [data-object-kind]').forEach(function(button) {
        button.classList.toggle('active', (button as HTMLElement).dataset.objectKind === kind);
    });
    loadList();
}

function configureStatusFilter() {
    var status = document.getElementById('semantic-status-filter');
    if (!status) return;
    status.hidden = _category !== 'quality' && _category !== 'links';
    if (_category === 'quality') {
        status.innerHTML = '<option value="pending">' + esc(t('semantic.status.pending')) + '</option><option value="reviewed">' + esc(t('semantic.status.reviewed')) + '</option><option value="all">' + esc(t('semantic.status.all')) + '</option>';
    } else if (_category === 'links') {
        status.innerHTML = '<option value="all">' + esc(t('semantic.status.all')) + '</option><option value="pending">' + esc(t('semantic.status.pending')) + '</option><option value="confirmed">' + esc(t('semantic.status.confirmed')) + '</option>';
    }
}

function requestOptions(): SemanticWorkbenchQuery {
    var search = document.getElementById('semantic-search');
    var status = document.getElementById('semantic-status-filter');
    return {
        tab: currentTab(),
        query: search ? (search as HTMLInputElement).value.trim() : '',
        status: status && !status.hidden ? (status as HTMLSelectElement).value : undefined,
        intensity: _intensity,
        limit: 100,
        offset: 0
    };
}

function categoryTitle() {
    if (_category === 'objects') return t('semantic.categories.objects') + ' · ' + t('semantic.tabs.' + _objectKind);
    return t('semantic.categories.' + _category);
}

function loadList() {
    if (!_visible || !window.api || !window.api.getSemanticWorkbench) return;
    const list = document.getElementById('semantic-workbench-list');
    if (!list) return;
    var seq = ++_loadSeq;
    list.innerHTML = '<div class="semantic-loading">' + esc(t('common.loading')) + '</div>';
    var title = document.getElementById('semantic-list-title');
    if (title) title.textContent = categoryTitle();
    window.api.getSemanticWorkbench(requestOptions()).then(function(result) {
        if (seq !== _loadSeq) return;
        if (!result || !result.success) throw new Error(result && result.message ? result.message : t('common.unknownError'));
        _items = result.items || [];
        _degradedHidden = result.degraded_hidden || 0;
        _selectedIndex = -1;
        var count = document.getElementById('semantic-list-count');
        if (count) count.textContent = t('semantic.itemCount', { count: result.total || 0 });
        renderList();
        if (_suppressAutoSelect) {
            // openObject 等待目标详情加载：不高亮/选中第一项，改为高亮列表中的目标项
            _suppressAutoSelect = false;
            var targetId = _pendingTargetId;
            _pendingTargetId = null;
            if (_items.length) {
                for (var i = 0; i < _items.length; i++) {
                    if (String(_items[i].id) === String(targetId)) {
                        _selectedIndex = i;
                        renderList();
                        break;
                    }
                }
            }
        } else if (_items.length) {
            selectItem(0);
        } else {
            renderEmptyDetail();
        }
    }).catch(function(error) {
        if (seq !== _loadSeq) return;
        _suppressAutoSelect = false;
        _pendingTargetId = null;
        list.innerHTML = '<div class="semantic-error">' + esc(t('semantic.loadFailed', { error: errText(error) })) + '</div>';
        renderEmptyDetail(errText(error));
    });
}

function renderList() {
    var list = document.getElementById('semantic-workbench-list');
    if (!list) return;
    if (!_items.length) {
        list.innerHTML = '<div class="semantic-empty">' + esc(t('semantic.empty')) + '</div>';
        return;
    }
    var html = '';
    if (_category === 'quality') {
        html += '<button type="button" class="semantic-list-action" data-quality-resolve-cross-kind>' + esc(t('semantic.resolveAllCrossKind')) + '</button>';
        html += '<button type="button" class="semantic-list-action" data-quality-enqueue-all-cross-kind>' + esc(t('semantic.enqueueAllCrossKind')) + '</button>';
    }
    html += _items.map(function(item, index) {
        var title = item.canonical_name || item.reason || linkTitle(item);
        var description = item.description || item.reason || '';
        var meta = listMeta(item);
        var cls = 'semantic-list-item' + (index === _selectedIndex ? ' active' : '');
        return '<button type="button" class="' + cls + '" data-semantic-index="' + index + '"><strong>' + esc(title) + '</strong>' + (description ? '<p>' + esc(description) + '</p>' : '') + '<span class="semantic-list-item-meta">' + meta + '</span></button>';
    }).join('');
    list.innerHTML = html;
    if (_degradedHidden > 0 && _category === 'objects') {
        list.insertAdjacentHTML('beforeend', '<div class="semantic-degraded-hint">' + esc(t('semantic.degradedHint', { count: _degradedHidden })) + '</div>');
    }
}

function listMeta(item: SemanticWorkbenchItem) {
    if (_category === 'objects') return '<span>' + esc(item.entity_type || t('semantic.tabs.' + _objectKind)) + '</span><span>' + esc(t('semantic.mentions', { count: item.mention_count || 0 })) + '</span>';
    if (_category === 'quality') return '<span>' + esc(t('semantic.qualityRules.' + item.rule)) + '</span><span>' + esc(t('semantic.status.' + (item.status || 'pending'))) + '</span>';
    return '<span>' + esc(t('semantic.status.' + (item.status || 'confirmed'))) + '</span>' + (item.has_reverse ? '<span>↔</span>' : '');
}

function linkTitle(item: SemanticWorkbenchItem) { return shortPath(item.from) + ' → ' + shortPath(item.to); }
function shortPath(path?: string) { var parts = String(path || '').split('/'); return parts[parts.length - 1] || path || ''; }

function selectItem(index: number) {
    if (!_items[index]) return;
    _selectedIndex = index;
    renderList();
    var item = _items[index];
    if (_category === 'objects') loadDetail(item);
    else if (_category === 'quality') renderQualityDetail(item);
    else renderLocalDetail(item);
}

function loadDetail(item: SemanticWorkbenchItem) {
    const detail = document.getElementById('semantic-workbench-detail');
    if (!detail || !window.api.getSemanticDetail) return;
    var id = item.id;
    if (!id) return;
    var kind = _objectKind === 'entities' ? 'entity' : 'concept';
    var seq = ++_detailSeq;
    detail.innerHTML = '<div class="semantic-loading">' + esc(t('common.loading')) + '</div>';
    window.api.getSemanticDetail(kind, id).then(function(result) {
        if (seq !== _detailSeq) return;
        if (!result || !result.success) throw new Error(result && result.message ? result.message : t('common.unknownError'));
        renderObjectDetail(kind, result.item || {});
    }).catch(function(error) {
        if (seq !== _detailSeq) return;
        detail.innerHTML = '<div class="semantic-error">' + esc(errText(error)) + '</div>';
    });
}

function openObject(kind: string, id?: string) {
    if ((kind !== 'entity' && kind !== 'concept') || !id) return;
    if (!isEnabled()) return;
    _category = 'objects';
    _objectKind = kind === 'entity' ? 'entities' : 'concepts';
    _pendingTargetId = id;
    _suppressAutoSelect = true;
    show('objects');
    loadDetail({ id: id });
}

function renderObjectDetail(kind: string, item: SemanticObjectDetail) {
    var detail = document.getElementById('semantic-workbench-detail');
    if (!detail) return;
    var title = item.canonical_name || '';
    var kicker = t('semantic.tabs.' + (kind === 'entity' ? 'entities' : 'concepts'));
    var description = item.description || '';
    var sources = item.sources || [];
    _activeDetail = item;
    _activeDetailKind = kind;
    var sourceHtml = sources.map(function(source: SemanticDetailSource) { return renderSource(source); }).join('');
    var typeLabel = item.entity_type || '';
    var topic = sources.length ? (sources[0].topic || '') : '';
    var topicActions = topic ? '<button data-preview-topic-page="' + esc(topic) + '">' + esc(t('semantic.previewTopicPage')) + '</button><button data-publish-topic-page="' + esc(topic) + '">' + esc(t('semantic.publishTopicPage')) + '</button>' : '';
    var pageControls = '<div class="semantic-actions"><button data-view-in-graph data-object-kind="' + kind + '" data-object-id="' + esc(item.id) + '">' + esc(t('semantic.viewInGraph')) + '</button><button data-preview-object-page data-object-kind="' + kind + '" data-object-id="' + esc(item.id) + '">' + esc(t('semantic.previewTopicPage')) + '</button><button data-publish-object-page data-object-kind="' + kind + '" data-object-id="' + esc(item.id) + '">' + esc(t('semantic.publishTopicPage')) + '</button>' + topicActions + '</div>';
    var controls = kind === 'entity' ? renderEntityAliasControls(item) + pageControls : pageControls;
    var audit = renderAudit(item.audit || []);
    var related = (item.related || []).map(function(relation: SemanticDetailRelated) {
        return '<button class="semantic-related-object" data-open-semantic-kind="' + esc(relation.object_kind) + '" data-open-semantic-id="' + esc(relation.object_id) + '">' + esc(relation.relation_type) + ' · ' + esc(relation.object_name) + '</button>';
    }).join('');
    var relatedSection = '<section class="semantic-detail-section"><h3>' + esc(t('semantic.related')) + '</h3>' + (related || '<div class="semantic-empty">' + esc(t('semantic.empty')) + '</div>') + '</section>';
    detail.innerHTML = '<div class="semantic-detail-inner"><p class="semantic-detail-kicker">' + esc(kicker) + '</p><h2>' + esc(title) + '</h2>' + (description ? '<p class="semantic-detail-description">' + esc(description) + '</p>' : '') + '<div class="semantic-detail-meta"><span>' + esc(typeLabel) + '</span><span>' + Math.round((item.confidence || 0) * 100) + '%</span><span>' + esc(t('semantic.sources', { count: sources.length })) + '</span></div>' + controls + relatedSection + '<section class="semantic-detail-section"><h3>' + esc(t('semantic.sourceLocations')) + '</h3>' + (sourceHtml || '<div class="semantic-empty">' + esc(t('semantic.empty')) + '</div>') + '</section>' + audit + '</div>';
}

function renderEntityAliasControls(item: SemanticObjectDetail) {
    var aliases = (item.aliases || []).map(function(alias: string) { return '<span class="semantic-alias-chip">' + esc(alias) + '</span>'; }).join('');
    return '<section class="semantic-detail-section"><h3>' + esc(t('semantic.aliases')) + '</h3><div class="semantic-aliases">' + (aliases || '<span class="semantic-muted">' + esc(t('semantic.noAliases')) + '</span>') + '</div><form class="semantic-alias-form"><input name="alias" required placeholder="' + esc(t('semantic.aliasPlaceholder')) + '"><button type="submit">' + esc(t('semantic.addAlias')) + '</button></form></section>';
}

function renderAudit(items: SemanticAuditEntry[]) {
    if (!items.length) return '';
    return '<section class="semantic-detail-section semantic-audit"><h3>' + esc(t('semantic.auditTitle')) + '</h3>' + items.map(function(item: SemanticAuditEntry) { return '<div><span>' + esc(t('semantic.auditActions.' + item.action)) + '</span><time>' + esc(item.created_at || '') + '</time></div>'; }).join('') + '</section>';
}

function renderSource(source: SemanticDetailSource) {
    var heading = (source.heading_path || []).join(' › ');
    var label = (source.title || shortPath(source.path)) + (heading ? ' · ' + heading : '') + ' · L' + (source.start_line || 1);
    return '<article class="semantic-source-card"><div class="semantic-source-heading"><button class="semantic-source" data-open-path="' + esc(source.path) + '">' + esc(label) + '</button></div><blockquote>' + esc(source.excerpt || '') + '</blockquote></article>';
}

function renderLocalDetail(item: SemanticWorkbenchItem) {
    if (_category === 'links') return renderLinkDetail(item);
}

function renderQualityDetail(item: SemanticWorkbenchItem) {
    var detail = document.getElementById('semantic-workbench-detail');
    if (!detail) return;
    _activeDetail = item;
    _activeDetailKind = 'quality';
    var candidateIds = item.candidate_ids || [];
    var candidates = (item.candidate_names || []).map(function(name: string, index: number) {
        var candidateId = candidateIds[index] || '';
        return '<li>' + (candidateId ? '<button data-quality-merge-candidate="' + esc(candidateId) + '">' + esc(name) + '</button>' : esc(name)) + '</li>';
    }).join('');
    var action = item.status === 'pending'
        ? '<button class="primary" data-quality-id="' + esc(item.id) + '" data-quality-status="reviewed">' + esc(t('semantic.markReviewed')) + '</button>'
        : '<button data-quality-id="' + esc(item.id) + '" data-quality-status="pending">' + esc(t('semantic.restorePending')) + '</button>';
    var inbox = item.status === 'pending' ? '<button data-quality-enqueue="' + esc(item.id) + '">' + esc(t('semantic.addToInbox')) + '</button>' : '';
    detail.innerHTML = '<div class="semantic-detail-inner"><p class="semantic-detail-kicker">' + esc(t('semantic.categories.quality')) + '</p><h2>' + esc(item.entity_name || '') + '</h2><div class="semantic-detail-meta"><span>' + esc(t('semantic.qualityRules.' + item.rule)) + '</span><span>' + esc(t('semantic.status.' + item.status)) + '</span><span>' + Math.round((item.confidence || 0) * 100) + '%</span></div><section class="semantic-detail-section"><h3>' + esc(t('semantic.qualityReason')) + '</h3><p>' + esc(item.reason || '') + '</p></section>' + (candidates ? '<section class="semantic-detail-section"><h3>' + esc(t('semantic.qualityCandidates')) + '</h3><ul>' + candidates + '</ul></section>' : '') + '<div class="semantic-actions"><button data-quality-open-entity="' + esc(item.entity_id) + '">' + esc(t('semantic.openEntity')) + '</button>' + inbox + action + '</div></div>';
}

function renderLinkDetail(item: SemanticWorkbenchItem) {
    var detail = document.getElementById('semantic-workbench-detail');
    if (!detail) return;
    var actions = item.status === 'pending' ? '<div class="semantic-actions"><button class="primary" data-link-action="confirm" data-from="' + esc(item.from) + '" data-to="' + esc(item.to) + '">' + esc(t('semantic.confirm')) + '</button><button data-link-action="reject" data-from="' + esc(item.from) + '" data-to="' + esc(item.to) + '">' + esc(t('semantic.reject')) + '</button></div>' : '';
    detail.innerHTML = '<div class="semantic-detail-inner"><p class="semantic-detail-kicker">' + esc(t('semantic.categories.links')) + '</p><h2>' + esc(t('semantic.linkRelation')) + '</h2><p class="semantic-detail-description">' + esc(item.reason || t('semantic.related')) + '</p><div class="semantic-detail-meta"><span>' + esc(t('semantic.status.' + item.status)) + '</span>' + (item.has_reverse ? '<span class="semantic-reverse">↔ ' + esc(t('semantic.bidirectional')) + '</span>' : '') + '</div><div class="semantic-route"><button class="semantic-link-endpoint" data-open-path="' + esc(item.from) + '">' + esc(item.from) + '</button><span>→</span><button class="semantic-link-endpoint" data-open-path="' + esc(item.to) + '">' + esc(item.to) + '</button></div>' + actions + '</div>';
}

function renderEmptyDetail(error?: string) {
    var detail = document.getElementById('semantic-workbench-detail');
    if (!detail) return;
    if (error) {
        detail.innerHTML = '<div class="semantic-error">' + esc(error) + '</div>';
        return;
    }
    var keys: Array<'documents' | 'blocks' | 'concepts' | 'entities'> = ['documents', 'blocks', 'concepts', 'entities'];
    var metrics = keys.map(function(key) {
        return '<div class="semantic-metric"><strong>' + esc(_overview[key] || 0) + '</strong><span>' + esc(t('semantic.metrics.' + key)) + '</span></div>';
    }).join('');
    detail.innerHTML = '<div class="semantic-detail-inner"><p class="semantic-detail-kicker">Semantic IR</p><h2>' + esc(t('semantic.categoryEmptyTitle')) + '</h2><p class="semantic-detail-description">' + esc(t('semantic.selectHint')) + '</p>' + narrativeSummaryHtml() + '<div class="semantic-metrics">' + metrics + '</div><section class="semantic-changes" id="semantic-changes"><h3>' + esc(t('semantic.changes.title')) + ' <span class="semantic-changes-window">' + esc(t('semantic.changes.window')) + '</span></h3><p class="semantic-detail-description">' + esc(t('semantic.changes.empty')) + '</p></section></div>';
    _recentAdded = null;
    loadChanges();
}

// 「你的知识库」叙事卡片：把概览指标转译为用户语言（PRD §10.10.1：仅陈述事实数量，无任何评分/健康度）。
// 主题覆盖数来自 get_semantic_overview；近 7 天新增来自 get_semantic_changes。
// 某数据缺失时优雅降级（省略对应短语）。
function narrativePhrases(): string[] {
    var overview = _overview;
    var phrases: string[] = [];
    var topics: number | string[] | undefined = overview.topics_with_changes;
    if (Array.isArray(topics)) topics = topics.length;
    if (typeof topics !== 'number' && typeof overview.topics === 'number') topics = overview.topics;
    if (typeof topics === 'number') {
        phrases.push(t('semantic.narrative.topics', { count: topics }));
    }
    if (typeof _recentAdded === 'number') {
        phrases.push(t('semantic.narrative.recent', { count: _recentAdded }));
    }
    return phrases;
}

function narrativeSummaryHtml() {
    var phrases = narrativePhrases();
    if (!phrases.length) return '';
    return '<section class="semantic-narrative-card" aria-label="' + esc(t('semantic.narrative.title')) + '"><h3 class="semantic-narrative-title">' + esc(t('semantic.narrative.title')) + '</h3><p class="semantic-narrative-text">' + phrases.map(esc).join(' &middot; ') + '</p></section>';
}

function updateNarrativeText() {
    var text = document.querySelector('.semantic-narrative-text');
    if (!text) return;
    var phrases = narrativePhrases();
    if (phrases.length) text.innerHTML = phrases.map(esc).join(' &middot; ');
}

function loadChanges() {
    if (!window.api || !window.api.getSemanticChanges) return;
    window.api.getSemanticChanges({ days: 7, limit: 8 }).then(function(result) {
        if (!result || !result.success) throw new Error((result && result.message) || '');
        renderChanges(result);
    }).catch(function() {
        var box = document.getElementById('semantic-changes');
        if (box) {
            var paragraph = box.querySelector('p');
            if (paragraph) paragraph.textContent = t('semantic.changes.loadFailed');
        }
    });
}

function renderChanges(result: SemanticChangesResult) {
    var box = document.getElementById('semantic-changes');
    if (!box) return;
    var counts = result.counts || [];
    var items = result.items || [];
    var total = result.total || 0;
    var summary: Record<string, number> = {};
    counts.forEach(function(entry: SemanticChangeCount) {
        var kind = entry.change_kind || '';
        summary[kind] = (summary[kind] || 0) + (entry.count || 0);
    });
    _recentAdded = summary.added || 0;
    updateNarrativeText();
    var badgeOrder = ['added', 'updated', 'invalidated', 'removed'];
    var badges = badgeOrder.filter(function(kind: string) { return summary[kind]; }).map(function(kind: string) {
        return '<span class="semantic-change-badge semantic-change-' + kind + '">' + esc(t('semantic.changes.' + kind)) + ' ' + summary[kind] + '</span>';
    }).join('');
    var rows = items.map(function(item: SemanticChangeItem) {
        var objectLabel = t('semantic.changes.objects.' + (item.object_kind || '')) || item.object_kind;
        var source = item.source_path ? '<span class="semantic-change-source">' + esc(item.source_path) + '</span>' : '';
        return '<li class="semantic-change-row"><span class="semantic-change-badge semantic-change-' + esc(item.change_kind) + '">' + esc(t('semantic.changes.' + item.change_kind)) + '</span><span class="semantic-change-kind">' + esc(objectLabel) + '</span><span class="semantic-change-label" title="' + esc(item.label || '') + '">' + esc(item.label || '') + '</span>' + source + '</li>';
    }).join('');
    var body = items.length
        ? '<ul class="semantic-change-list">' + rows + '</ul><p class="semantic-changes-total">' + esc(t('semantic.changes.total', { total: total })) + '</p>'
        : '<p class="semantic-detail-description">' + esc(t('semantic.changes.empty')) + '</p>';
    box.innerHTML = '<h3>' + esc(t('semantic.changes.title')) + ' <span class="semantic-changes-window">' + esc(t('semantic.changes.window')) + '</span></h3>' + (badges ? '<div class="semantic-change-summary">' + badges + '</div>' : '') + body;
}

function loadOverview() {
    if (!window.api || !window.api.getSemanticWorkbench) return;
    window.api.getSemanticWorkbench({ tab: 'overview' }).then(function(result) {
        if (!result || !result.success) return;
        _overview = result.overview || {};
        _promptVersionStatus = result.prompt_version_status || null;
        renderCoverage(result.compile_job || null);
        if (_selectedIndex < 0 && !_suppressAutoSelect) renderEmptyDetail();
        if (result.compile_job && result.compile_job.status === 'running') scheduleCompilePoll();
    }).catch(function() {});
}

function renderCoverage(job: SemanticCompileJob | null) {
    var coverage = document.getElementById('semantic-coverage');
    var button = document.getElementById('semantic-compile-all');
    var progress = document.getElementById('semantic-compile-progress');
    var versionHint = document.getElementById('semantic-version-hint');
    var source = _overview.source_documents || 0;
    var compiled = _overview.documents || 0;
    var percent = source ? Math.min(100, Math.round(compiled * 100 / source)) : 0;
    if (coverage) {
        coverage.textContent = compiled + '/' + source;
        coverage.title = t('semantic.coverageLabel', { percent: percent, uncompiled: _overview.uncompiled_documents || 0 });
    }
    if (versionHint) {
        var pvs = _promptVersionStatus;
        if (pvs && pvs.prompt_version_stale) {
            versionHint.textContent = t('semantic.versionHint', { version: pvs.prompt_version_latest || '' });
            versionHint.hidden = false;
            versionHint.title = t('semantic.versionHintTitle', { current: pvs.prompt_version || '', latest: pvs.prompt_version_latest || '' });
        } else {
            versionHint.hidden = true;
        }
    }
    var running = job && job.status === 'running';
    if (button) { (button as HTMLButtonElement).disabled = !!running; button.textContent = t(running ? 'semantic.compiling' : 'semantic.compileAll'); }
    if (progress) {
        progress.hidden = !job;
        progress.textContent = job ? (job.message || '') : '';
    }
}

function startCompileAll() {
    if (!window.api || !window.api.startSemanticFullCompile) return;
    var button = document.getElementById('semantic-compile-all');
    if (button) (button as HTMLButtonElement).disabled = true;
    window.api.startSemanticFullCompile().then(function(result) {
        if (!result || !result.success) throw new Error(result && result.message ? result.message : t('common.unknownError'));
        renderCoverage(result.job || null);
        scheduleCompilePoll();
    }).catch(function(error) {
        if (button) (button as HTMLButtonElement).disabled = false;
        if (window.ToastModule) window.ToastModule.error(errText(error));
    });
}

function scheduleCompilePoll() {
    clearTimeout(_compileTimer);
    if (!_visible) return;
    _compileTimer = setTimeout(function() {
        if (!window.api || !window.api.getSemanticCompileStatus) return;
        window.api.getSemanticCompileStatus().then(function(result) {
            var job = result && result.job;
            renderCoverage(job || null);
            loadOverview();
            if (job && job.status === 'running') scheduleCompilePoll();
            else loadList();
        }).catch(function() { scheduleCompilePoll(); });
    }, 1600);
}

function openSource(path?: string) {
    if (!path) return;
    deactivate();
    if (window.TreeModule && window.TreeModule.selectFile) window.TreeModule.selectFile(path, shortPath(path));
    else if (typeof window.showPreview === 'function') window.showPreview({ path: path });
}

function onDetailClick(event: MouseEvent) {
    var target = event.target as Element | null;
    if (!target) return;
    var viewInGraph = closestButton(target, '[data-view-in-graph]');
    if (viewInGraph) {
        if (window.SemanticGraphModule && window.SemanticGraphModule.locateObject) {
            window.SemanticGraphModule.locateObject(viewInGraph.dataset.objectKind || '', viewInGraph.dataset.objectId || '');
        }
        return;
    }
    var relatedObject = closestButton(target, '[data-open-semantic-kind]');
    if (relatedObject) {
        openObject(relatedObject.dataset.openSemanticKind || '', relatedObject.dataset.openSemanticId);
        return;
    }
    var source = closestButton(target, '[data-open-path]');
    if (source) return openSource(source.dataset.openPath);
    var previewTopic = closestButton(target, '[data-preview-topic-page]');
    if (previewTopic && window.api.getSemanticTopicWikiPage) {
        var previewButton = previewTopic;
        previewButton.disabled = true;
        window.api.getSemanticTopicWikiPage(previewButton.dataset.previewTopicPage || '').then(function(result) {
            if (!result || !result.success) throw new Error((result && result.message) || t('common.unknownError'));
            var detail = document.getElementById('semantic-workbench-detail');
            if (detail) detail.innerHTML = '<div class="semantic-detail-inner"><p class="semantic-detail-kicker">' + esc(t('semantic.topicPagePreview')) + '</p><h2>' + esc(result.topic) + '</h2><pre class="semantic-topic-page-preview">' + esc(result.content || '') + '</pre></div>';
        }).catch(function(error) {
            if (window.ToastModule) window.ToastModule.error(errText(error));
        }).finally(function() { previewButton.disabled = false; });
        return;
    }
    var previewObject = closestButton(target, '[data-preview-object-page]');
    if (previewObject && window.api.getSemanticObjectWikiPage) {
        window.api.getSemanticObjectWikiPage(previewObject.dataset.objectKind || '', previewObject.dataset.objectId || '').then(function(result) {
            if (!result || !result.success) throw new Error((result && result.message) || t('common.unknownError'));
            var detail = document.getElementById('semantic-workbench-detail');
            if (detail) detail.innerHTML = '<div class="semantic-detail-inner"><pre class="semantic-topic-page-preview">' + esc(result.content || '') + '</pre></div>';
        }).catch(function(error) { if (window.ToastModule) window.ToastModule.error(errText(error)); });
        return;
    }
    var publishObject = closestButton(target, '[data-publish-object-page]');
    if (publishObject && window.api.publishSemanticObjectWikiPage) {
        window.api.publishSemanticObjectWikiPage(publishObject.dataset.objectKind || '', publishObject.dataset.objectId || '').then(function(result) {
            if (!result || !result.success) throw new Error((result && result.message) || t('common.unknownError'));
            if (window.ToastModule) window.ToastModule.success(t('semantic.topicPagePublished'));
        }).catch(function(error) { if (window.ToastModule) window.ToastModule.error(errText(error)); });
        return;
    }
    var publishTopic = closestButton(target, '[data-publish-topic-page]');
    if (publishTopic && window.api.publishSemanticTopicWikiPage) {
        var publishButton = publishTopic;
        publishButton.disabled = true;
        window.api.publishSemanticTopicWikiPage(publishButton.dataset.publishTopicPage || '').then(function(result) {
            if (!result || !result.success) throw new Error((result && result.message) || t('common.unknownError'));
            if (window.ToastModule) window.ToastModule.success(t('semantic.topicPagePublished'));
        }).catch(function(error) {
            if (window.ToastModule) window.ToastModule.error(errText(error));
        }).finally(function() { publishButton.disabled = false; });
        return;
    }
    var qualityEntity = closestButton(target, '[data-quality-open-entity]');
    if (qualityEntity) {
        _category = 'objects';
        _objectKind = 'entities';
        show('objects');
        loadDetail({ id: qualityEntity.dataset.qualityOpenEntity });
        return;
    }
    const quality = closestButton(target, '[data-quality-id]');
    if (quality && window.api.reviewSemanticEntityQuality) {
        quality.disabled = true;
        window.api.reviewSemanticEntityQuality(quality.dataset.qualityId || '', quality.dataset.qualityStatus || '').then(function(result) {
            if (!result || !result.success) throw new Error((result && result.message) || t('common.unknownError'));
            loadList();
        }).catch(function(error) {
            quality.disabled = false;
            if (window.ToastModule) window.ToastModule.error(errText(error));
        });
        return;
    }
    const enqueueQuality = closestButton(target, '[data-quality-enqueue]');
    if (enqueueQuality && window.api.enqueueSemanticEntityQuality) {
        enqueueQuality.disabled = true;
        window.api.enqueueSemanticEntityQuality(enqueueQuality.dataset.qualityEnqueue || '').then(function(result) {
            if (!result || !result.success) throw new Error((result && result.message) || t('common.unknownError'));
            if (window.ToastModule) window.ToastModule.success(t('semantic.qualityAddedToInbox'));
        }).catch(function(error) {
            enqueueQuality.disabled = false;
            if (window.ToastModule) window.ToastModule.error(errText(error));
        });
        return;
    }
    const enqueueAllCrossKind = closestButton(target, '[data-quality-enqueue-all-cross-kind]');
    if (enqueueAllCrossKind && window.api.enqueueCrossKindSemanticMerges) {
        enqueueAllCrossKind.disabled = true;
        window.api.enqueueCrossKindSemanticMerges().then(function(result) {
            if (!result || !result.success) throw new Error((result && result.message) || t('common.unknownError'));
            if (window.ToastModule) window.ToastModule.success(t('semantic.enqueueAllCrossKindDone', { count: result.count || 0 }));
        }).catch(function(error) {
            enqueueAllCrossKind.disabled = false;
            if (window.ToastModule) window.ToastModule.error(errText(error));
        });
        return;
    }
    const resolveCrossKind = closestButton(target, '[data-quality-resolve-cross-kind]');
    if (resolveCrossKind && window.api.resolveCrossKindMerges) {
        if (!window.confirm(t('semantic.resolveAllCrossKindConfirm'))) return;
        resolveCrossKind.disabled = true;
        window.api.resolveCrossKindMerges().then(function(result) {
            if (!result || !result.success) throw new Error((result && result.message) || t('common.unknownError'));
            var stats = result.stats || {};
            if (window.ToastModule) window.ToastModule.success(t('semantic.resolveAllCrossKindDone', { total: result.total || 0, merged: (stats.merge_entity || 0) + (stats.merge_concept || 0), kept: stats.keep_both || 0, skipped: stats.skip || 0 }));
            loadList();
        }).catch(function(error) {
            resolveCrossKind.disabled = false;
            if (window.ToastModule) window.ToastModule.error(errText(error));
        });
        return;
    }
    const mergeCandidate = closestButton(target, '[data-quality-merge-candidate]');
    if (mergeCandidate && _activeDetail && _activeDetail.entity_id && window.api.getSemanticEntityMergePreview) {
        var activeEntityId = _activeDetail.entity_id;
        mergeCandidate.disabled = true;
        window.api.getSemanticEntityMergePreview(activeEntityId, mergeCandidate.dataset.qualityMergeCandidate || '').then(function(result) {
            if (!result || !result.success) throw new Error((result && result.message) || t('common.unknownError'));
            var source = result.source || {};
            var targetObject = result.target || {};
            var impact = result.impact || {};
            var sourceImpact = impact[source.id] || {};
            var targetImpact = impact[targetObject.id] || {};
            var detail = document.getElementById('semantic-workbench-detail');
            if (detail) detail.innerHTML = '<div class="semantic-detail-inner"><p class="semantic-detail-kicker">' + esc(t('semantic.mergePreview')) + '</p><h2>' + esc(source.canonical_name || '') + ' → ' + esc(targetObject.canonical_name || '') + '</h2><p class="semantic-detail-description">' + esc(result.message || '') + '</p><section class="semantic-detail-section"><h3>' + esc(t('semantic.mergeImpact')) + '</h3><div class="semantic-route"><span>' + esc(source.canonical_name || '') + ' · ' + esc(t('semantic.mergeImpactSummary', { mentions: sourceImpact.mentions || 0, aliases: (sourceImpact.aliases || []).length, relations: sourceImpact.relations || 0 })) + '</span><span>→</span><span>' + esc(targetObject.canonical_name || '') + ' · ' + esc(t('semantic.mergeImpactSummary', { mentions: targetImpact.mentions || 0, aliases: (targetImpact.aliases || []).length, relations: targetImpact.relations || 0 })) + '</span></div></section><div class="semantic-actions"><button class="danger" data-confirm-entity-merge data-merge-source="' + esc(source.id) + '" data-merge-target="' + esc(targetObject.id) + '">' + esc(t('semantic.confirmEntityMerge')) + '</button></div></div>';
        }).catch(function(error) {
            mergeCandidate.disabled = false;
            if (window.ToastModule) window.ToastModule.error(errText(error));
        });
        return;
    }
    const confirmMerge = closestButton(target, '[data-confirm-entity-merge]');
    if (confirmMerge && window.api.mergeSemanticEntities) {
        if (!window.confirm(t('semantic.confirmEntityMergeWarning'))) return;
        confirmMerge.disabled = true;
        window.api.mergeSemanticEntities(confirmMerge.dataset.mergeSource || '', confirmMerge.dataset.mergeTarget || '').then(function(result) {
            if (!result || !result.success) throw new Error((result && result.message) || t('common.unknownError'));
            if (window.ToastModule) window.ToastModule.success(result.message || t('semantic.entityMerged'));
            show('objects');
        }).catch(function(error) {
            confirmMerge.disabled = false;
            if (window.ToastModule) window.ToastModule.error(errText(error));
        });
        return;
    }
    const link = closestButton(target, '[data-link-action]');
    if (!link) return;
    link.disabled = true;
    var promise = link.dataset.linkAction === 'confirm' ? window.api.confirmLink(link.dataset.from || '', link.dataset.to || '') : window.api.rejectLink(link.dataset.from || '', link.dataset.to || '');
    promise.then(loadList).catch(function(error) {
        link.disabled = false;
        if (window.ToastModule) window.ToastModule.error(errText(error));
    });
}

function onDetailSubmit(event: SubmitEvent) {
    var target = event.target as Element | null;
    if (!target) return;
    var aliasForm = target.closest('.semantic-alias-form') as HTMLFormElement | null;
    if (aliasForm && _activeDetail && _activeDetail.id && window.api.addSemanticEntityAlias) {
        event.preventDefault();
        var activeId = _activeDetail.id;
        var aliasInput = aliasForm.elements.namedItem('alias') as HTMLInputElement | null;
        var alias = aliasInput ? aliasInput.value.trim() : '';
        if (!alias) return;
        window.api.addSemanticEntityAlias(activeId, alias).then(function(result) {
            if (!result || !result.success) throw new Error(result && result.message ? result.message : t('common.unknownError'));
            loadDetail({ id: activeId });
        }).catch(function(error) { if (window.ToastModule) window.ToastModule.error(errText(error)); });
    }
}

function applyVisibilityConfig() {
    var ui = window.uiConfig;
    if (ui) {
        applyVisibilityConfigWith(ui);
        return;
    }
    if (window.api && window.api.getUiConfig) {
        window.api.getUiConfig().then(function(cfg) {
            if (cfg) applyVisibilityConfigWith(cfg);
        }).catch(function() {});
    }
}

function applyVisibilityConfigWith(ui: UiConfig) {
    if (!ui) return;
    // localStorage 优先（后端不再持久化这三个键，仅作迁移期兜底）
    if (window.SettingsSemantic && window.SettingsSemantic.readSemanticWorkbenchPrefs) {
        try {
            var stored = window.SettingsSemantic.readSemanticWorkbenchPrefs();
            ui = Object.assign({}, ui, stored);
        } catch (e) { /* noop, fall back to ui */ }
    }
    _workbenchEnabled = ui.semantic_workbench_enabled !== false;
    var group = document.getElementById('semantic-sidebar-group');
    if (group) group.style.display = _workbenchEnabled ? '' : 'none';
    if (!_workbenchEnabled) {
        if (_visible) hide();
        return;
    }
    // 只认侧栏真实存在的类别：历史配置里可能留着已下线的 tab 值，
    // 直接照单渲染会把所有入口隐藏掉。
    var available: string[] = [];
    document.querySelectorAll('#semantic-categories [data-category]').forEach(function(button) {
        available.push((button as HTMLElement).dataset.category || '');
    });
    var tabs: string[] = (Array.isArray(ui.semantic_workbench_tabs) ? ui.semantic_workbench_tabs : []).filter(function(tab: string) {
        return available.indexOf(tab) !== -1;
    });
    if (!tabs.length) tabs = available.slice();
    _enabledCategories = tabs.slice();
    var visible: Record<string, boolean> = {};
    tabs.forEach(function(tab: string) { visible[tab] = true; });
    document.querySelectorAll('#semantic-categories [data-category]').forEach(function(button) {
        (button as HTMLElement).style.display = visible[(button as HTMLElement).dataset.category as string] ? '' : 'none';
    });
    if (_category && !visible[_category]) {
        var fallback = tabs[0] || 'objects';
        _category = fallback;
        document.querySelectorAll('#semantic-categories [data-category]').forEach(function(button) {
            button.classList.toggle('active', (button as HTMLElement).dataset.category === _category);
        });
        if (_visible) {
            _selectedIndex = -1;
            loadList();
        }
    }
    if (['light', 'standard', 'deep'].indexOf(ui.semantic_workbench_intensity) !== -1) {
        _intensity = ui.semantic_workbench_intensity;
    } else {
        _intensity = 'standard';
    }
}

function init() {
    var categories = document.getElementById('semantic-categories');
    if (categories) categories.addEventListener('click', function(event: MouseEvent) {
        var target = event.target as Element | null;
        var button = target ? target.closest('[data-category]') : null;
        if (button) setCategory((button as HTMLElement).dataset.category || '');
    });
    var objectSwitch = document.getElementById('semantic-object-switch');
    if (objectSwitch) objectSwitch.addEventListener('click', function(event: MouseEvent) {
        var target = event.target as Element | null;
        var button = target ? target.closest('[data-object-kind]') : null;
        if (button) setObjectKind((button as HTMLElement).dataset.objectKind || '');
    });
    var list = document.getElementById('semantic-workbench-list');
    if (list) list.addEventListener('click', function(event: MouseEvent) {
        var target = event.target as Element | null;
        var button = target ? target.closest('[data-semantic-index]') : null;
        if (button) selectItem(Number((button as HTMLElement).dataset.semanticIndex));
    });
    var detail = document.getElementById('semantic-workbench-detail');
    if (detail) { detail.addEventListener('click', onDetailClick); detail.addEventListener('submit', onDetailSubmit); }
    var refresh = document.getElementById('semantic-refresh');
    if (refresh) refresh.addEventListener('click', function() { loadOverview(); loadList(); });
    var close = document.getElementById('semantic-close');
    if (close) close.addEventListener('click', hide);
    var compile = document.getElementById('semantic-compile-all');
    if (compile) compile.addEventListener('click', startCompileAll);
    var search = document.getElementById('semantic-search');
    if (search) search.addEventListener('input', function() { clearTimeout(_searchTimer); _searchTimer = setTimeout(loadList, 220); });
    var status = document.getElementById('semantic-status-filter');
    if (status) status.addEventListener('change', loadList);
    configureStatusFilter();
    applyVisibilityConfig();
}

window.SemanticWorkbenchModule = { init: init, show: show, hide: hide, deactivate: deactivate, load: loadList, openObject: openObject, isVisible: function() { return _visible; }, applyVisibilityConfig: applyVisibilityConfig, isEnabled: isEnabled, enabledCategories: function() { return _enabledCategories.slice(); } };

})();
