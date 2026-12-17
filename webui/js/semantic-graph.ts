// ============================================================================
// semantic-graph.js —— 语义关系星云图（实体/概念/文档共现网络）
// 职责：语义图谱模式下的 D3 力导向渲染、scope 控件、缩放交互与点击导航。
// 对外：window.SemanticGraphModule
//   数据:  load / getState
//   交互:  zoomIn / zoomOut / zoomReset / refresh / setModeActive
// 依赖（调用时动态读取，无加载期耦合）：
//   window.api.getSemanticGraphData、window.AppState、window.t
//   window.SemanticWorkbenchModule.openObject、window.TreeModule.selectFile
// ============================================================================
(function() { 'use strict';

var _state = {
    scope: 'auto',          // auto | all | doc
    limit: 80,
    includeDocs: false,
    minShare: 2,
    loading: false,
    error: null,
    data: null,
    // 关系类型过滤：{code: true} 表示该类型被隐藏（PRD §10.3 图例 + 多选过滤）。
    hiddenTypes: {} as Record<string, any>,
    relationTypes: null as any[] | null,
    // 双击节点展开一跳：以该对象为中心并入邻居。
    centerId: '',
    // 宏观布局：force（力导向）| hierarchy（分层）| cluster（主题聚类）。
    layout: 'force'
};

var _data: any = null;
var _typeMap: Record<string, any> = {};
var _selectedNode: any = null;
var _pendingFocus: string | null = null;
var _svg: any = null;
var _simulation: any = null;
var _zoom: any = null;
var _rootG: any = null;
var _nodesG: any = null;
var _edgesG: any = null;
var _linkEls: any = null;
var _nodeEls: any = null;
// 两节点路径模式：依次点击起点、终点后高亮最短路（PRD §10.3）。
var _pathMode = false;
var _pathStart: any = null;

var _ENTITY_COLORS: Record<string, any> = {
    product: '#5B7DB1',
    artifact: '#8fa9d0',
    model: '#4a90d9',
    organization: '#2f6fb3',
    person: '#1f4e79',
    protocol: '#9bb8e0',
    other: '#86a9d6'
};
var _CONCEPT_COLOR = '#7c4dff';
var _DOC_COLOR = '#9aa0a6';
var _EDGE_COLOR = 'rgba(120,140,170,0.35)';
var _HIGHLIGHT_EDGE_COLOR = 'rgba(90,120,200,0.7)';
var _PATH_COLOR = '#e85d3a';

// 关系维度 → 边样式（层级/功能/时序/对比/结构/演化，PRD §10.3）。
var _DIMENSION_STYLES: Record<string, any> = {
    '层级': { color: '#5B7DB1', dash: null },
    '功能': { color: '#3F9E6B', dash: null },
    '时序': { color: '#D9913C', dash: null },
    '对比': { color: '#C45B83', dash: '5 3' },
    '结构': { color: '#9AA0A6', dash: '2 3' },
    '演化': { color: '#8A6AD4', dash: '7 3' }
};
var _DIMENSION_I18N: Record<string, string> = {
    '层级': 'graph.dimension.hierarchy',
    '功能': 'graph.dimension.function',
    '时序': 'graph.dimension.sequence',
    '对比': 'graph.dimension.contrast',
    '结构': 'graph.dimension.structure',
    '演化': 'graph.dimension.evolution'
};
var _FALLBACK_DIMENSION = '结构';

function t(key: any, params?: any) {
    return (window.t && window.t(key, params)) || key;
}

function _container() {
    return document.getElementById('semantic-graph-container');
}

function _graphBody() {
    return document.getElementById('graph-panel-body');
}

function _resolveScope() {
    if (_state.scope === 'doc') return 'doc';
    if (_state.scope === 'all') return 'all';
    // auto：当前有打开文档则按文档，否则全库
    var current = window.AppState && window.AppState.selectedFilePath;
    return current ? 'doc' : 'all';
}

function _currentFilePath() {
    return window.AppState && window.AppState.selectedFilePath;
}

function _buildRequest() {
    var scope = _resolveScope();
    var req: any = {
        scope: scope,
        limit: _state.limit,
        min_share: _state.minShare,
        include_docs: _state.includeDocs
    };
    if (scope !== 'all' && _currentFilePath()) {
        req.filter = _currentFilePath();
    }
    if (_state.centerId) req.center_id = _state.centerId;
    return req;
}

function _nodeColor(d: any) {
    if (d.kind === 'concept') return _CONCEPT_COLOR;
    if (d.kind === 'doc') return _DOC_COLOR;
    return _ENTITY_COLORS[d.entity_type] || _ENTITY_COLORS.other;
}

// ---- 关系类型（14 类单一事实源，后端 describe_relation_types 序列化）----

function _typeLabel(item: any) {
    if (!item) return '';
    var key = 'graph.relation.' + item.code;
    var label = t(key);
    return label === key ? (item.label || item.code) : label;
}

function _dimensionColor(dimension: any) {
    var style = _DIMENSION_STYLES[dimension];
    return style ? style.color : _EDGE_COLOR;
}

function _dimensionDash(dimension: any) {
    var style = _DIMENSION_STYLES[dimension];
    return style ? style.dash : null;
}

function _edgeColor(edge: any) {
    var item = _typeMap[edge && edge.relation_type];
    return _dimensionColor(item ? item.dimension : _FALLBACK_DIMENSION);
}

function _edgeDash(edge: any) {
    if (!edge) return null;
    if (edge.pending) return '4 3';
    var item = _typeMap[edge.relation_type];
    return _dimensionDash(item ? item.dimension : _FALLBACK_DIMENSION);
}

function _setRelationTypes(types: any[]) {
    _state.relationTypes = types && types.length ? types : null;
    _typeMap = {};
    (types || []).forEach(function(item: any) { _typeMap[item.code] = item; });
}

// 数据里出现但类型清单缺失的边（历史数据），以结构维度兜底并补进过滤面板。
function _mergeObservedTypes(data: any) {
    if (!_state.relationTypes) return;
    (data && data.edges ? data.edges : []).forEach(function(e: any) {
        var code = e.relation_type;
        if (!code || _typeMap[code]) return;
        var pseudo = { code: code, label: code, dimension: _FALLBACK_DIMENSION, pending: !!e.pending };
        _typeMap[code] = pseudo;
        _state.relationTypes!.push(pseudo);
    });
}

function _loadRelationTypes() {
    if (_state.relationTypes && _state.relationTypes.length) return Promise.resolve(_state.relationTypes);
    if (!window.api || !window.api.getSemanticRelationTypes) return Promise.resolve([]);
    return window.api.getSemanticRelationTypes().then(function(res: any) {
        var types = (res && res.success && res.types) || [];
        _setRelationTypes(types);
        return types;
    }).catch(function() { return []; });
}

function _relationTypes() {
    if (_state.relationTypes && _state.relationTypes.length) return _state.relationTypes;
    // RPC 未就绪时的兜底：从当前数据里出现的边类型推导。
    var seen: Record<string, any> = {};
    ((_data && _data.edges) || []).forEach(function(e: any) {
        if (e.relation_type && !seen[e.relation_type]) {
            seen[e.relation_type] = {
                code: e.relation_type,
                label: e.relation_type,
                dimension: _FALLBACK_DIMENSION,
                pending: !!e.pending
            };
        }
    });
    return Object.keys(seen).map(function(k) { return seen[k]; });
}

function _hasHiddenTypes() {
    return Object.keys(_state.hiddenTypes).some(function(k) { return _state.hiddenTypes[k]; });
}

// 应用关系类型过滤后的可见图：过滤生效时只保留仍有可见边的节点。
function _visibleGraph(data: any) {
    var links = ((data && data.edges) || []).filter(function(e: any) {
        return !_state.hiddenTypes[e.relation_type];
    });
    var filtering = _hasHiddenTypes();
    var endpoints: Record<string, boolean> = {};
    links.forEach(function(e: any) {
        endpoints[e.source] = true;
        endpoints[e.target] = true;
    });
    var nodes = ((data && data.nodes) || []).filter(function(n: any) {
        return !filtering || !!endpoints[n.id];
    });
    return { links: links, nodes: nodes, filtering: filtering };
}

function _nodeRadius(d: any) {
    if (d.kind === 'doc') return Math.max(3, Math.min(8, 2 + Math.sqrt(d.count || 1) * 0.6));
    return Math.max(5, Math.min(22, 3 + Math.sqrt(d.count || 1) * 1.8));
}

function _edgeWidth(d: any) {
    return Math.max(0.5, Math.min(3.5, Math.sqrt(d.weight || 1) * 0.8));
}

function _edgeOpacity(d: any) {
    return d.pending ? 0.32 : 0.55;
}

function _nodeFontSize(d: any) {
    var r = _nodeRadius(d);
    return (d.kind === 'doc') ? '7px' : (r > 14 ? '9px' : '8px');
}

function _displayName(d: any) {
    var name = d.name || d.id;
    return name.length > 14 ? name.slice(0, 13) + '…' : name;
}

function _nodeRelationBreakdown(d: any) {
    if (!_data || !d || !d.id) return [];
    var counts: Record<string, number> = {};
    (_data.edges || []).forEach(function(e: any) {
        if (_state.hiddenTypes[e.relation_type]) return;
        if (e.source !== d.id && e.target !== d.id) return;
        counts[e.relation_type] = (counts[e.relation_type] || 0) + (e.weight || 1);
    });
    return Object.keys(counts)
        .map(function(code) { return { code: code, weight: counts[code] }; })
        .sort(function(a, b) { return b.weight - a.weight; })
        .slice(0, 6);
}

function _nodeTooltip(d: any) {
    var lines = [];
    if (d.kind === 'entity') {
        lines.push(t('graph.semantic.entity') + ': ' + d.name);
        lines.push(t('graph.semantic.entityType') + ': ' + (d.entity_type || 'other'));
    } else if (d.kind === 'concept') {
        lines.push(t('graph.semantic.concept') + ': ' + d.name);
    } else {
        lines.push(t('graph.semantic.doc') + ': ' + d.name);
    }
    lines.push(t('graph.semantic.mentionCount', { count: d.count || 0 }));
    if (typeof d.confidence === 'number' && d.confidence > 0) {
        lines.push(t('graph.semantic.confidence') + ': ' + Math.round(d.confidence * 100) + '%');
    }
    var breakdown = _nodeRelationBreakdown(d);
    if (breakdown.length) {
        lines.push('');
        lines.push(t('graph.semantic.relationBreakdown'));
        breakdown.forEach(function(item: any) {
            lines.push('· ' + _typeLabel(_typeMap[item.code] || { code: item.code }) + ' ×' + item.weight);
        });
    }
    if (d.description) lines.push(d.description.length > 120 ? d.description.slice(0, 119) + '…' : d.description);
    return lines.join('\n');
}

// ---- 一跳邻居面板（复用 get_semantic_neighbors）----

function _neighborPanel() {
    return document.getElementById('semantic-neighbor-panel');
}

function _hideNeighbors() {
    var panel = _neighborPanel();
    if (panel) panel.style.display = 'none';
    _selectedNode = null;
}

function _bindNeighborPanel() {
    var panel = _neighborPanel();
    if (!panel || panel.dataset.bound === '1') return;
    panel.dataset.bound = '1';
    var closeBtn = document.getElementById('semantic-neighbor-close');
    if (closeBtn) closeBtn.addEventListener('click', function() { _hideNeighbors(); });
    var openBtn = document.getElementById('semantic-neighbor-open');
    if (openBtn) openBtn.addEventListener('click', function() {
        if (_selectedNode) _openInWorkbench(_selectedNode.kind, _selectedNode.object_id);
    });
    var resetBtn = document.getElementById('semantic-neighbor-reset');
    if (resetBtn) resetBtn.addEventListener('click', function() { clearCenter(); });
}

function _directionArrow(relations: any[]) {
    var hasOut = relations.some(function(r: any) { return r.direction === 'out'; });
    var hasIn = relations.some(function(r: any) { return r.direction === 'in'; });
    if (hasOut && hasIn) return '↔';
    return hasIn ? '←' : '→';
}

function _findNodeByObject(objectId: any) {
    var nodes = (_data && _data.nodes) || [];
    for (var i = 0; i < nodes.length; i++) {
        if (nodes[i].kind !== 'doc' && nodes[i].object_id === objectId) return nodes[i];
    }
    return null;
}

function _openInWorkbench(kind: any, objectId: any) {
    if (window.SemanticWorkbenchModule && window.SemanticWorkbenchModule.openObject) {
        window.SemanticWorkbenchModule.openObject(kind, objectId);
    }
}

function _selectNode(d: any) {
    _highlight(d);
    if (d.kind === 'entity' || d.kind === 'concept') _showNeighbors(d);
}

function _navigateNeighbor(nb: any) {
    if (nb.kind === 'doc' && nb.path) {
        var fileName = (nb.path.split('/').pop() || '').replace(/\.md$/i, '');
        if (window.TreeModule && window.TreeModule.selectFile) window.TreeModule.selectFile(nb.path, fileName);
        return;
    }
    var node = _findNodeByObject(nb.id);
    if (node) {
        _selectNode(node);
        return;
    }
    if (nb.kind === 'entity' || nb.kind === 'concept') _openInWorkbench(nb.kind, nb.id);
}

function _renderNeighbors(listEl: HTMLElement, neighbors: any[]) {
    if (!neighbors.length) {
        var empty = document.createElement('div');
        empty.className = 'semantic-neighbor-empty';
        empty.textContent = t('graph.semantic.neighborEmpty');
        listEl.appendChild(empty);
        return;
    }
    neighbors.forEach(function(nb: any) {
        var relations = nb.relations || [];
        var main = document.createElement('button');
        main.type = 'button';
        main.className = 'semantic-neighbor-main';

        var nameRow = document.createElement('span');
        nameRow.className = 'semantic-neighbor-name';
        var arrow = document.createElement('span');
        arrow.className = 'semantic-neighbor-arrow';
        arrow.textContent = _directionArrow(relations);
        nameRow.appendChild(arrow);
        nameRow.appendChild(document.createTextNode(nb.name || nb.id));

        var meta = document.createElement('span');
        meta.className = 'semantic-neighbor-meta';
        meta.textContent = relations.map(function(r: any) {
            return _typeLabel(_typeMap[r.relation_type] || { code: r.relation_type });
        }).join(' / ');
        if (relations.some(function(r: any) { return r.edge_status === 'pending'; })) {
            var badge = document.createElement('span');
            badge.className = 'semantic-neighbor-badge';
            badge.textContent = t('graph.semantic.pendingBadge');
            meta.appendChild(document.createTextNode(' '));
            meta.appendChild(badge);
        }

        main.appendChild(nameRow);
        main.appendChild(meta);

        var evidence = relations.filter(function(r: any) { return r.evidence_text; })[0];
        if (evidence) {
            var evidenceEl = document.createElement('span');
            evidenceEl.className = 'semantic-neighbor-evidence';
            var text = String(evidence.evidence_text);
            evidenceEl.textContent = text.length > 80 ? text.slice(0, 79) + '…' : text;
            evidenceEl.title = text;
            main.appendChild(evidenceEl);
        }
        main.addEventListener('click', function() { _navigateNeighbor(nb); });
        listEl.appendChild(main);
    });
}

function _showNeighbors(d: any) {
    if (!d || !d.object_id || (d.kind !== 'entity' && d.kind !== 'concept')) return;
    var panel = _neighborPanel();
    var listEl = document.getElementById('semantic-neighbor-list');
    var titleEl = document.getElementById('semantic-neighbor-title');
    if (!panel || !listEl) return;
    var list: HTMLElement = listEl;
    _selectedNode = d;
    togglePendingPanel(false);
    panel.style.display = 'block';
    if (titleEl) titleEl.textContent = (d.name || d.id) + ' · ' + t('graph.semantic.neighbors');
    var resetBtn = document.getElementById('semantic-neighbor-reset');
    if (resetBtn) resetBtn.style.display = _state.centerId ? '' : 'none';
    list.textContent = '';
    var loading = document.createElement('div');
    loading.className = 'semantic-neighbor-empty';
    loading.textContent = t('common.loading');
    list.appendChild(loading);
    if (!window.api || !window.api.getSemanticNeighbors) return;

    var req: any = { object_id: d.object_id, include_pending: true, limit: 50 };
    var activeTypes = _relationTypes()
        .filter(function(item: any) { return !_state.hiddenTypes[item.code]; })
        .map(function(item: any) { return item.code; });
    if (_state.relationTypes && activeTypes.length) req.relation_types = activeTypes;

    window.api.getSemanticNeighbors(req).then(function(result: any) {
        if (_selectedNode !== d) return;
        list.textContent = '';
        if (!result || !result.success) throw new Error((result && result.message) || t('common.unknownError'));
        _renderNeighbors(list, result.neighbors || []);
    }).catch(function(err: any) {
        if (_selectedNode !== d) return;
        list.textContent = '';
        var errorEl = document.createElement('div');
        errorEl.className = 'semantic-neighbor-empty';
        errorEl.textContent = String((err && err.message) || err);
        list.appendChild(errorEl);
    });
}

// 双击：以该节点为中心展开一跳邻居（后端 center_id 并入）。
function _expandAround(d: any) {
    if (!d || !d.object_id || (d.kind !== 'entity' && d.kind !== 'concept')) return;
    _state.centerId = String(d.object_id);
    _state.scope = 'all';
    var scopeEl = document.getElementById('semantic-graph-scope') as HTMLSelectElement | null;
    if (scopeEl) scopeEl.value = 'all';
    _pendingFocus = String(d.object_id);
    refresh();
}

function clearCenter() {
    _state.centerId = '';
    _pendingFocus = null;
    _hideNeighbors();
    refresh();
}

// 语义工作台「在图中查看」：打开语义图并以该对象为中心定位。
function locateObject(kind: any, objectId: any) {
    if (!objectId) return;
    if (window.SemanticWorkbenchModule && window.SemanticWorkbenchModule.deactivate) {
        window.SemanticWorkbenchModule.deactivate();
    }
    _state.scope = 'all';
    _state.centerId = String(objectId);
    _pendingFocus = String(objectId);
    var scopeEl = document.getElementById('semantic-graph-scope') as HTMLSelectElement | null;
    if (scopeEl) scopeEl.value = 'all';

    var graphPanel = document.getElementById('graph-panel');
    var wasClosed = !graphPanel || graphPanel.style.display === 'none';
    if (wasClosed && typeof window.toggleGraphPanel === 'function') {
        window.toggleGraphPanel();
        if (window.AppState && window.AppState.graphMode === 'semantic') return;
    }
    if (!window.AppState || window.AppState.graphMode !== 'semantic') {
        if (window.switchGraphMode) {
            window.switchGraphMode('semantic');
            return;
        }
    }
    refresh();
}

// ---- 待确认关系治理面板（确认 / 驳回）----

var _pendingFocusIds: string[] = [];

function _pendingPanel() {
    return document.getElementById('semantic-pending-panel');
}

function _pendingListEl() {
    return document.getElementById('semantic-pending-list') as HTMLElement | null;
}

function _renderPendingItems(list: HTMLElement, items: any[]) {
    if (!items.length) {
        var empty = document.createElement('div');
        empty.className = 'semantic-pending-empty';
        empty.textContent = t('graph.semantic.pendingEmpty');
        list.appendChild(empty);
        return;
    }
    items.forEach(function(item: any) {
        var row = document.createElement('div');
        row.className = 'semantic-pending-item';
        row.dataset.relationId = item.id;

        var pair = document.createElement('div');
        pair.className = 'semantic-pending-pair';
        var source = document.createElement('span');
        source.textContent = item.source.name;
        var type = document.createElement('span');
        type.className = 'semantic-pending-type';
        type.textContent = _typeLabel(_typeMap[item.relation_type] || { code: item.relation_type })
            + ' · ' + Math.round((item.confidence || 0) * 100) + '%';
        var target = document.createElement('span');
        target.textContent = item.target.name;
        pair.appendChild(source);
        pair.appendChild(type);
        pair.appendChild(target);
        row.appendChild(pair);

        var evidenceText = item.evidence_text || item.doc_title || item.doc_path || '';
        if (evidenceText) {
            var evidence = document.createElement('div');
            evidence.className = 'semantic-pending-evidence';
            evidence.textContent = evidenceText;
            evidence.title = evidenceText;
            row.appendChild(evidence);
        }

        var actions = document.createElement('div');
        actions.className = 'semantic-pending-actions';
        var accept = document.createElement('button');
        accept.type = 'button';
        accept.className = 'semantic-pending-btn';
        accept.dataset.action = 'accept';
        accept.textContent = t('common.confirm');
        var reject = document.createElement('button');
        reject.type = 'button';
        reject.className = 'semantic-pending-btn reject';
        reject.dataset.action = 'reject';
        reject.textContent = t('graph.semantic.pendingReject');
        actions.appendChild(accept);
        actions.appendChild(reject);
        row.appendChild(actions);

        list.appendChild(row);
    });
}

function _highlightPendingItems() {
    var list = _pendingListEl();
    if (!list || !_pendingFocusIds.length) return;
    var ids = _pendingFocusIds;
    _pendingFocusIds = [];
    list.querySelectorAll('.semantic-pending-item').forEach(function(el: any) {
        if (ids.indexOf(el.dataset.relationId) < 0) return;
        el.classList.add('focus');
        if (el.scrollIntoView) el.scrollIntoView({ block: 'nearest' });
    });
}

function refreshPendingList() {
    var listEl = _pendingListEl();
    if (!listEl) return Promise.resolve();
    var list: HTMLElement = listEl;
    list.textContent = '';
    var loading = document.createElement('div');
    loading.className = 'semantic-pending-empty';
    loading.textContent = t('common.loading');
    list.appendChild(loading);
    if (!window.api || !window.api.listSemanticPendingRelations) return Promise.resolve();
    return window.api.listSemanticPendingRelations({ limit: 200 }).then(function(result: any) {
        list.textContent = '';
        if (!result || !result.success) throw new Error((result && result.message) || t('common.unknownError'));
        var items = result.items || [];
        _renderPendingItems(list, items);
        _highlightPendingItems();
        var titleEl = document.getElementById('semantic-pending-title');
        if (titleEl) {
            var total = (result.meta && result.meta.total) || items.length;
            titleEl.textContent = t('graph.semantic.pendingTitle') + ' · ' + total;
        }
    }).catch(function(err: any) {
        list.textContent = '';
        var errorEl = document.createElement('div');
        errorEl.className = 'semantic-pending-empty';
        errorEl.textContent = String((err && err.message) || err);
        list.appendChild(errorEl);
    });
}

function _updateRelation(relationId: string, status: any) {
    if (!relationId || !window.api || !window.api.updateSemanticRelationStatus) return;
    window.api.updateSemanticRelationStatus(relationId, status).then(function(res: any) {
        if (!res || !res.success) throw new Error((res && res.message) || t('common.unknownError'));
        if (window.ToastModule) window.ToastModule.success(t('graph.semantic.pendingUpdated'));
        refreshPendingList();
        load();
    }).catch(function(err: any) {
        if (window.ToastModule) window.ToastModule.error(String((err && err.message) || err));
    });
}

function togglePendingPanel(force?: any) {
    var panel = _pendingPanel();
    if (!panel) return;
    var open = typeof force === 'boolean' ? force : panel.style.display === 'none';
    panel.style.display = open ? 'block' : 'none';
    var btn = document.getElementById('semantic-graph-pending-btn');
    if (btn) btn.classList.toggle('active', open);
    if (open) {
        _hideNeighbors();
        refreshPendingList();
    }
}

function _bindPendingPanel() {
    var panel = _pendingPanel();
    if (!panel || panel.dataset.bound === '1') return;
    panel.dataset.bound = '1';
    var closeBtn = document.getElementById('semantic-pending-close');
    if (closeBtn) closeBtn.addEventListener('click', function() { togglePendingPanel(false); });
    var list = _pendingListEl();
    if (!list) return;
    list.addEventListener('click', function(evt: any) {
        var btn = evt.target.closest('[data-action]');
        var item = evt.target.closest('.semantic-pending-item');
        if (!btn || !item) return;
        _updateRelation(item.dataset.relationId, btn.dataset.action === 'accept' ? 'active' : 'rejected');
    });
}

// 图上点击 pending 边：打开治理面板并定位到对应关系。
function _showPendingForEdge(edge: any) {
    _pendingFocusIds = edge.pending_ids || [];
    togglePendingPanel(true);
}

// RELATED_TO 兜底边占比超限：只保留 RELATED_TO 边便于集中治理。
function _focusRelatedTo() {
    _relationTypes().forEach(function(item: any) {
        if (item.code === 'RELATED_TO') delete _state.hiddenTypes[item.code];
        else _state.hiddenTypes[item.code] = true;
    });
    _applyFilter();
    toggleRelationFilter(true);
}

// ---- 宏观布局：分层（IS_A/PART_OF）与主题聚类 ----

function _hierarchyLevels(nodes: any[], links: any[]) {
    var parents: Record<string, string[]> = {};
    nodes.forEach(function(n: any) { parents[n.id] = []; });
    links.forEach(function(l: any) {
        if (l.relation_type !== 'IS_A' && l.relation_type !== 'PART_OF') return;
        var source = typeof l.source === 'object' ? l.source.id : l.source;
        var target = typeof l.target === 'object' ? l.target.id : l.target;
        if (parents[source] && parents[target]) parents[source].push(target);
    });
    var levels: Record<string, number> = {};
    nodes.forEach(function(n: any) { levels[n.id] = 0; });
    // 松弛求层级，最多 8 层并自然截断环。
    for (var pass = 0; pass < 8; pass++) {
        var changed = false;
        nodes.forEach(function(n: any) {
            (parents[n.id] || []).forEach(function(parent: string) {
                var next = (levels[parent] || 0) + 1;
                if (next < 8 && levels[n.id] < next) {
                    levels[n.id] = next;
                    changed = true;
                }
            });
        });
        if (!changed) break;
    }
    return levels;
}

function _clusterCenters(nodes: any[], width: number, height: number) {
    var keys: Record<string, boolean> = {};
    nodes.forEach(function(n: any) { if (n.topic) keys[n.topic] = true; });
    var topics = Object.keys(keys);
    var centers: Record<string, any> = {};
    topics.forEach(function(topic: string, index: number) {
        var angle = (index / Math.max(1, topics.length)) * Math.PI * 2;
        centers[topic] = {
            x: width / 2 + Math.cos(angle) * width * 0.28,
            y: height / 2 + Math.sin(angle) * height * 0.28
        };
    });
    return centers;
}

function _applyLayout(sim: any, nodes: any[], links: any[], width: number, height: number) {
    if (_state.layout === 'hierarchy') {
        var levels = _hierarchyLevels(nodes, links);
        var maxLevel = 0;
        nodes.forEach(function(n: any) { maxLevel = Math.max(maxLevel, levels[n.id] || 0); });
        var top = 48;
        var bottom = Math.max(top + 40, height - 48);
        var step = maxLevel > 0 ? (bottom - top) / maxLevel : 0;
        sim.force('layerY', window.d3.forceY(function(d: any) {
            return maxLevel > 0 ? top + (levels[d.id] || 0) * step : height / 2;
        }).strength(1.1));
        sim.force('layerX', window.d3.forceX(width / 2).strength(0.02));
        var linkForce = sim.force('link');
        if (linkForce) linkForce.distance(70).strength(0.08);
        return;
    }
    if (_state.layout === 'cluster') {
        var centers = _clusterCenters(nodes, width, height);
        sim.force('clusterX', window.d3.forceX(function(d: any) {
            var center = centers[d.topic];
            return center ? center.x : width / 2;
        }).strength(function(d: any) { return d.topic ? 0.2 : 0.02; }));
        sim.force('clusterY', window.d3.forceY(function(d: any) {
            var center = centers[d.topic];
            return center ? center.y : height / 2;
        }).strength(function(d: any) { return d.topic ? 0.2 : 0.02; }));
    }
}

function _updateLayoutLabel() {
    var btn = document.getElementById('semantic-graph-layout-btn');
    if (!btn) return;
    var label = btn.querySelector('span') || btn;
    label.textContent = t('graph.semantic.layout.' + _state.layout);
    btn.classList.toggle('active', _state.layout !== 'force');
}

function cycleLayout() {
    var order = ['force', 'hierarchy', 'cluster'];
    var index = order.indexOf(_state.layout);
    _state.layout = order[(index + 1) % order.length];
    _updateLayoutLabel();
    if (!_data) return;
    _render(_data);
    _updateStats(_data);
    _renderLegend(_data);
    if (_selectedNode) {
        var still = _findNodeByObject(_selectedNode.object_id);
        if (still) _highlight(still);
    }
}

// ---- 快照导出（SVG / PNG）----

function _svgSize() {
    var node = _svg && _svg.node();
    return {
        width: node ? (node.clientWidth || Number(node.getAttribute('width')) || 800) : 800,
        height: node ? (node.clientHeight || Number(node.getAttribute('height')) || 560) : 560
    };
}

function _serializeSvg() {
    if (!_svg) return '';
    var source = _svg.node() as SVGSVGElement;
    if (!source) return '';
    var clone = source.cloneNode(true) as SVGSVGElement;
    clone.setAttribute('xmlns', 'http://www.w3.org/2000/svg');
    var originals = source.querySelectorAll('*');
    var clones = clone.querySelectorAll('*');
    for (var i = 0; i < originals.length && i < clones.length; i++) {
        var cs = window.getComputedStyle(originals[i] as Element);
        (clones[i] as Element).setAttribute(
            'style',
            'font-family:' + cs.fontFamily +
            ';font-size:' + cs.fontSize +
            ';fill:' + cs.fill +
            ';stroke:' + cs.stroke +
            ';stroke-width:' + cs.strokeWidth +
            ';opacity:' + cs.opacity
        );
    }
    var size = _svgSize();
    var rect = document.createElementNS('http://www.w3.org/2000/svg', 'rect');
    rect.setAttribute('x', '0');
    rect.setAttribute('y', '0');
    rect.setAttribute('width', String(size.width));
    rect.setAttribute('height', String(size.height));
    rect.setAttribute('fill', '#ffffff');
    clone.insertBefore(rect, clone.firstChild);
    return '<?xml version="1.0" encoding="UTF-8"?>\n' + new XMLSerializer().serializeToString(clone);
}

function _saveExport(content: string, format: string) {
    if (!content || !window.api || !window.api.exportSemanticGraph) return;
    window.api.exportSemanticGraph({ content: content, format: format, name: 'semantic-graph' })
        .then(function(res: any) {
            if (!res || !res.success) throw new Error((res && res.message) || t('common.unknownError'));
            if (window.ToastModule) window.ToastModule.success(t('graph.semantic.exported'));
            if (window.api.revealInFinder && res.path) {
                window.api.revealInFinder(res.path).catch(function() {});
            }
        })
        .catch(function(err: any) {
            if (window.ToastModule) window.ToastModule.error(String((err && err.message) || err));
        });
}

function exportSvg() {
    _saveExport(_serializeSvg(), 'svg');
}

function exportPng() {
    var content = _serializeSvg();
    if (!content) return;
    var size = _svgSize();
    var blob = new Blob([content], { type: 'image/svg+xml;charset=utf-8' });
    var url = URL.createObjectURL(blob);
    var img = new Image();
    img.onload = function() {
        try {
            var scale = 2;
            var canvas = document.createElement('canvas');
            canvas.width = Math.round(size.width * scale);
            canvas.height = Math.round(size.height * scale);
            var ctx = canvas.getContext('2d');
            if (!ctx) return;
            ctx.fillStyle = '#ffffff';
            ctx.fillRect(0, 0, canvas.width, canvas.height);
            ctx.setTransform(scale, 0, 0, scale, 0, 0);
            ctx.drawImage(img, 0, 0, size.width, size.height);
            _saveExport(canvas.toDataURL('image/png'), 'png');
        } finally {
            URL.revokeObjectURL(url);
        }
    };
    img.onerror = function() { URL.revokeObjectURL(url); };
    img.src = url;
}

function _clearSvg() {
    if (_simulation) {
        _simulation.stop();
        _simulation = null;
    }
    if (_svg) {
        _svg.selectAll('*').remove();
        _svg.remove();
        _svg = null;
    }
    _rootG = _nodesG = _edgesG = null;
    _linkEls = _nodeEls = null;
    _pathStart = null;
    _zoom = null;
}

function _render(data: any) {
    var body = _graphBody();
    var container = _container();
    if (!container || !body) return;
    container.style.display = 'block';
    // 清理 G3 渲染的 svg（本面板 body 内可能已有其他 svg）
    _clearSvg();
    body.querySelectorAll('svg').forEach(function(s) { s.remove(); });

    var visible = _visibleGraph(data);
    if (!visible.nodes.length) {
        _showEmpty();
        return;
    }

    var width = container.clientWidth || body.clientWidth || 800;
    var height = container.clientHeight || body.clientHeight || 560;

    _svg = window.d3.select(container)
        .append('svg')
        .attr('width', width)
        .attr('height', height)
        .style('display', 'block')
        .style('width', '100%')
        .style('height', '100%');

    _zoom = window.d3.zoom()
        .scaleExtent([0.25, 6])
        .on('zoom', function(evt: any) {
            if (_rootG) _rootG.attr('transform', evt.transform);
            var pct = document.getElementById('semantic-graph-zoom-percent');
            if (pct) pct.textContent = Math.round(evt.transform.k * 100) + '%';
        });
    _svg.call(_zoom);

    _rootG = _svg.append('g');
    _edgesG = _rootG.append('g');
    _nodesG = _rootG.append('g');

    var links = visible.links.map(function(e: any) {
        return {
            source: e.source,
            target: e.target,
            weight: e.weight || 1,
            relation_type: e.relation_type,
            pending: !!e.pending,
            pending_ids: e.pending_ids || []
        };
    });
    var nodes = visible.nodes.map(function(n: any) {
        return Object.assign({}, n, { weight: n.count || 1 });
    });
    var idIndex: Record<string, any> = {};
    nodes.forEach(function(n: any) { idIndex[n.id] = n; });
    links = links.filter(function(l: any) { return idIndex[l.source] && idIndex[l.target]; });

    var linkEls = _edgesG.selectAll('line').data(links).enter().append('line')
        .attr('stroke', function(d: any) { return _edgeColor(d); })
        .attr('stroke-width', function(d: any) { return _edgeWidth(d); })
        .attr('stroke-dasharray', function(d: any) { return _edgeDash(d); })
        .style('opacity', function(d: any) { return _edgeOpacity(d); });

    // 边 tooltip：关系类型 + 共现强度（维度颜色见左侧过滤面板）。
    linkEls.append('title').text(function(d: any) {
        var label = _typeLabel(_typeMap[d.relation_type] || { code: d.relation_type });
        return label + ' ×' + d.weight + (d.pending ? ' · ' + t('graph.semantic.pendingBadge') : '');
    });

    // 点击 pending 边：打开待确认关系面板并定位。
    linkEls.on('click', function(evt: any, d: any) {
        if (!d.pending) return;
        evt.stopPropagation();
        _showPendingForEdge(d);
    });

    var nodeEls = _nodesG.selectAll('g').data(nodes).enter().append('g')
        .attr('class', function(d: any) { return 'semantic-graph-node semantic-graph-node-' + (d.kind || 'object'); })
        .style('cursor', 'pointer');

    nodeEls.append('circle')
        .attr('r', function(d: any) { return _nodeRadius(d); })
        .attr('fill', function(d: any) { return _nodeColor(d); })
        .attr('stroke', 'rgba(255,255,255,0.85)')
        .attr('stroke-width', 1);

    nodeEls.append('text')
        .attr('dy', function(d: any) { return _nodeRadius(d) + 11; })
        .attr('text-anchor', 'middle')
        .attr('font-size', function(d: any) { return _nodeFontSize(d); })
        .attr('fill', function(d: any) {
            return d.kind === 'concept' ? 'var(--color-tag, #6a3de8)' : 'var(--text-muted, #777)';
        })
        .style('pointer-events', 'none')
        .text(function(d: any) { return _displayName(d); });

    nodeEls.append('title').text(function(d: any) { return _nodeTooltip(d); });

    nodeEls.on('click', function(evt: any, d: any) {
        evt.stopPropagation();
        _onNodeClick(d);
    });

    nodeEls.on('dblclick', function(evt: any, d: any) {
        evt.stopPropagation();
        _expandAround(d);
    });

    _linkEls = linkEls;
    _nodeEls = nodeEls;
    _pathStart = null;

    _simulation = window.d3.forceSimulation(nodes)
        .force('link', window.d3.forceLink(links).id(function(d: any) { return d.id; })
            .distance(function(l: any) { return Math.max(40, 110 - (l.weight || 1) * 4); })
            .strength(0.35))
        .force('charge', window.d3.forceManyBody().strength(-160))
        .force('collide', window.d3.forceCollide().radius(function(d: any) { return _nodeRadius(d) + 14; }))
        .force('center', window.d3.forceCenter(width / 2, height / 2))
        .on('tick', function() {
            linkEls
                .attr('x1', function(d: any) { return d.source.x; })
                .attr('y1', function(d: any) { return d.source.y; })
                .attr('x2', function(d: any) { return d.target.x; })
                .attr('y2', function(d: any) { return d.target.y; });
            nodeEls.attr('transform', function(d: any) { return 'translate(' + d.x + ',' + d.y + ')'; });
        });

    _applyLayout(_simulation, nodes, links, width, height);

    // 点击空白取消高亮
    _svg.on('click', function() {
        _highlight(null);
        if (_pathMode) {
            _clearPathHighlight();
            _pathStart = null;
            _pathHint(t('graph.semantic.pathStart'));
        }
    });
}

function _highlight(activeNode: any) {
    if (!_svg || !_data) return;
    _nodesG.selectAll('g').each(function(this: any, d: any) {
        window.d3.select(this).select('circle').attr('stroke',
            activeNode && d.id === activeNode.id ? _PATH_COLOR : 'rgba(255,255,255,0.85)');
    });
    _edgesG.selectAll('line')
        .attr('stroke', function(l: any) {
            if (!activeNode) return _edgeColor(l);
            return (l.source.id === activeNode.id || l.target.id === activeNode.id) ? _HIGHLIGHT_EDGE_COLOR : _edgeColor(l);
        })
        .style('opacity', function(l: any) {
            if (!activeNode) return _edgeOpacity(l);
            return (l.source.id === activeNode.id || l.target.id === activeNode.id) ? 0.95 : 0.15;
        });
}

function _pathHint(text?: any) {
    var body = _graphBody();
    if (!body) return;
    var el = document.getElementById('semantic-path-hint');
    if (!el) {
        el = document.createElement('div');
        el.id = 'semantic-path-hint';
        el.className = 'semantic-path-hint';
        body.appendChild(el);
    }
    el.textContent = text || '';
    el.style.display = text ? 'block' : 'none';
}

function _edgeOnPath(edge: any, hops: any[]) {
    var s = edge.source && edge.source.object_id;
    var t = edge.target && edge.target.object_id;
    return hops.some(function(h: any) {
        return (s === h.source && t === h.target) || (s === h.target && t === h.source);
    });
}

function _clearPathHighlight() {
    if (_nodeEls) {
        _nodeEls.style('opacity', 1);
        _nodeEls.select('circle')
            .attr('stroke', 'rgba(255,255,255,0.85)')
            .attr('stroke-width', 1);
    }
    if (_linkEls) {
        _linkEls
            .attr('stroke', function(d: any) { return _edgeColor(d); })
            .attr('stroke-width', function(d: any) { return _edgeWidth(d); })
            .attr('stroke-dasharray', function(d: any) { return _edgeDash(d); })
            .style('opacity', function(d: any) { return _edgeOpacity(d); });
    }
}

function _highlightPath(nodes: any[], hops: any[]) {
    var ids: Record<string, boolean> = {};
    var byObject: Record<string, string> = {};
    ((_data && _data.nodes) || []).forEach(function(n: any) {
        if (n.object_id) byObject[n.object_id] = n.id;
    });
    nodes.forEach(function(n: any) { ids[byObject[n.id] || n.id] = true; });
    if (_nodeEls) {
        _nodeEls.style('opacity', function(d: any) { return ids[d.id] ? 1 : 0.16; });
        _nodeEls.select('circle')
            .attr('stroke', function(d: any) { return ids[d.id] ? _PATH_COLOR : 'rgba(255,255,255,0.85)'; })
            .attr('stroke-width', function(d: any) { return ids[d.id] ? 2 : 1; });
    }
    if (_linkEls) {
        _linkEls
            .attr('stroke', function(l: any) { return _edgeOnPath(l, hops) ? _PATH_COLOR : _edgeColor(l); })
            .attr('stroke-width', function(l: any) { return _edgeOnPath(l, hops) ? 2.5 : _edgeWidth(l); })
            .style('opacity', function(l: any) { return _edgeOnPath(l, hops) ? 1 : 0.08; });
    }
}

function _pickPathNode(d: any) {
    if (!_pathStart) {
        _pathStart = d;
        _clearPathHighlight();
        if (_nodeEls) {
            _nodeEls.select('circle')
                .attr('stroke', function(n: any) { return n.id === d.id ? _PATH_COLOR : 'rgba(255,255,255,0.85)'; })
                .attr('stroke-width', function(n: any) { return n.id === d.id ? 2 : 1; });
        }
        _pathHint(t('graph.semantic.pathEnd'));
        return;
    }
    if (d.id === _pathStart.id) return;
    _requestPath(_pathStart, d);
}

function _requestPath(start: any, end: any) {
    if (!window.api || !window.api.getSemanticPath || !start.object_id || !end.object_id) return;
    _pathHint(t('graph.semantic.pathLoading'));
    window.api.getSemanticPath({ source_id: start.object_id, target_id: end.object_id, max_depth: 5 })
        .then(function(result: any) {
            if (!result || !result.success) {
                _pathHint((result && result.message) || t('graph.semantic.pathNone'));
                return;
            }
            if (!result.path || !result.path.edges.length) {
                _clearPathHighlight();
                _pathHint(t('graph.semantic.pathNone'));
                _pathStart = null;
                return;
            }
            _highlightPath(result.path.nodes || [], result.path.edges || []);
            _pathHint(t('graph.semantic.pathHops', { count: result.path.length }));
            _pathStart = null;
        })
        .catch(function(err: any) {
            _pathHint('加载失败: ' + (err && err.message ? err.message : String(err)));
        });
}

function _setPathMode(active: any) {
    _pathMode = !!active;
    _pathStart = null;
    var btn = document.getElementById('semantic-graph-path-btn');
    if (btn) btn.classList.toggle('active', _pathMode);
    _clearPathHighlight();
    _pathHint(_pathMode ? t('graph.semantic.pathStart') : '');
}

function togglePathMode() {
    _setPathMode(!_pathMode);
}

function _onNodeClick(d: any) {
    if (_pathMode) {
        _pickPathNode(d);
        return;
    }
    if (d.kind === 'doc' && d.path) {
        var fileName = (d.path.split('/').pop() || '').replace(/\.md$/i, '');
        if (window.TreeModule && window.TreeModule.selectFile) {
            window.TreeModule.selectFile(d.path, fileName);
        }
        return;
    }
    // 单击：高亮并展示一跳邻居；双击：以该节点为中心展开。
    _selectNode(d);
}

function _updateStats(data: any) {
    var notesEl = document.getElementById('graph-stat-notes');
    var topicsEl = document.getElementById('graph-stat-topics');
    if (!notesEl || !topicsEl) return;
    var visible = _visibleGraph(data);
    notesEl.textContent = visible.nodes.length;
    topicsEl.textContent = visible.links.length;

    // RELATED_TO 兜底边占比告警：点击数字只看 RELATED_TO，便于集中治理。
    var stats = (data && data.meta && data.meta.relation_stats) || null;
    var warning = !!(stats && stats.related_to_warning);
    topicsEl.classList.toggle('graph-stat-warning', warning);
    topicsEl.style.cursor = warning ? 'pointer' : '';
    topicsEl.onclick = warning ? function() { _focusRelatedTo(); } : null;
    document.querySelectorAll('.graph-stats-bar [data-i18n]').forEach(function(el) { (el as HTMLElement).style.display = 'none'; });
    notesEl.title = t('graph.semantic.objectSuffix');
    topicsEl.title = warning
        ? t('graph.semantic.relatedToWarning', { ratio: Math.round((stats!.related_to_ratio || 0) * 100) })
        : t('graph.semantic.edgeSuffix');
}

function _renderLegend(data: any) {
    var legend = document.getElementById('graph-legend');
    if (!legend) return;
    var visible = _visibleGraph(data);
    var hasEntities = visible.nodes.some(function(n: any) { return n.kind === 'entity'; });
    var hasConcepts = visible.nodes.some(function(n: any) { return n.kind === 'concept'; });
    var hasDocs = visible.nodes.some(function(n: any) { return n.kind === 'doc'; });
    var html = '';
    if (hasEntities) html += '<span class="graph-legend-item"><span class="graph-legend-dot" style="background:#5B7DB1"></span>' + t('graph.semantic.entity') + '</span>';
    if (hasConcepts) html += '<span class="graph-legend-item"><span class="graph-legend-dot" style="background:' + _CONCEPT_COLOR + '"></span>' + t('graph.semantic.concept') + '</span>';
    if (hasDocs) html += '<span class="graph-legend-item"><span class="graph-legend-dot" style="background:' + _DOC_COLOR + '"></span>' + t('graph.semantic.doc') + '</span>';
    // 边图例按维度聚合：只展示当前可见边里出现的维度。
    var dims: Record<string, number> = {};
    visible.links.forEach(function(e: any) {
        var item = _typeMap[e.relation_type];
        var dim = item ? item.dimension : _FALLBACK_DIMENSION;
        dims[dim] = (dims[dim] || 0) + 1;
    });
    Object.keys(_DIMENSION_STYLES).forEach(function(dim) {
        if (!dims[dim]) return;
        html += '<span class="graph-legend-item"><span class="graph-legend-line" style="background:' + _DIMENSION_STYLES[dim].color + '"></span>' + t(_DIMENSION_I18N[dim]) + '</span>';
    });
    legend.innerHTML = html;
    legend.style.display = html ? '' : 'none';
}

// ---- 关系类型过滤面板（14 类，多选显隐）----

function _renderFilterPanel() {
    var listEl = document.getElementById('semantic-filter-list');
    if (!listEl) return;
    var list: HTMLElement = listEl;
    var types = _relationTypes();
    list.innerHTML = '';
    if (!types.length) {
        var empty = document.createElement('div');
        empty.className = 'semantic-filter-empty';
        empty.textContent = t('graph.semantic.empty');
        list.appendChild(empty);
        return;
    }
    types.forEach(function(item: any) {
        var hidden = !!_state.hiddenTypes[item.code];
        var row = document.createElement('label');
        row.className = 'semantic-filter-item' + (hidden ? ' muted' : '');
        var input = document.createElement('input');
        input.type = 'checkbox';
        input.checked = !hidden;
        input.addEventListener('change', function() {
            _setTypeVisible(item.code, input.checked);
        });
        var swatch = document.createElement('span');
        swatch.className = 'semantic-filter-swatch';
        swatch.style.background = _dimensionColor(item.dimension);
        var label = document.createElement('span');
        label.className = 'semantic-filter-label';
        label.textContent = _typeLabel(item);
        row.appendChild(input);
        row.appendChild(swatch);
        row.appendChild(label);
        if (item.pending) {
            var badge = document.createElement('span');
            badge.className = 'semantic-filter-badge';
            badge.textContent = t('graph.semantic.pendingBadge');
            row.appendChild(badge);
        }
        list.appendChild(row);
    });
}

function _applyFilter() {
    _renderFilterPanel();
    if (!_data) return;
    _render(_data);
    _updateStats(_data);
    _renderLegend(_data);
    if (_selectedNode) {
        var still = _findNodeByObject(_selectedNode.object_id);
        if (still) _highlight(still);
        else _hideNeighbors();
    }
    var pct = document.getElementById('semantic-graph-zoom-percent');
    if (pct) pct.textContent = '100%';
}

function _setTypeVisible(code: any, visible: any) {
    if (visible) delete _state.hiddenTypes[code];
    else _state.hiddenTypes[code] = true;
    _applyFilter();
}

function setAllTypes(visible: any) {
    _relationTypes().forEach(function(item: any) {
        if (visible) delete _state.hiddenTypes[item.code];
        else _state.hiddenTypes[item.code] = true;
    });
    _applyFilter();
}

function toggleRelationFilter(force?: any) {
    var panel = document.getElementById('semantic-relation-filter');
    if (!panel) return;
    var open = typeof force === 'boolean' ? force : panel.style.display === 'none';
    if (open) _renderFilterPanel();
    panel.style.display = open ? 'block' : 'none';
    var btn = document.getElementById('semantic-graph-relation-btn');
    if (btn) btn.classList.toggle('active', open);
}

function _showEmpty(message?: any) {
    _clearSvg();
    var container = _container();
    if (!container) return;
    container.style.display = 'block';
    container.innerHTML = '<div class="graph-empty" style="display:block;">' + (message || t('graph.semantic.empty')) + '</div>';
}

async function load() {
    await window.loadLazyScript('d3.min.js').catch(function() { return false; });
    await _loadRelationTypes();
    _bindNeighborPanel();
    _bindPendingPanel();
    _updateLayoutLabel();
    const container = _container();
    if (!container) return;
    _state.error = null;
    _state.loading = true;
    var loading = document.getElementById('graph-loading');
    if (loading) loading.style.display = 'block';

    var req = _buildRequest();
    if (!window.api || !window.api.getSemanticGraphData) {
        _showEmpty('API 未就绪');
        if (loading) loading.style.display = 'none';
        return;
    }
    window.api.getSemanticGraphData(req).then(function(result) {
        _state.loading = false;
        if (loading) loading.style.display = 'none';
        if (!result || !result.success) {
            _showEmpty((result && result.message) || t('graph.semantic.empty'));
            return;
        }
        _data = result;
        _mergeObservedTypes(result);
        container.innerHTML = '';
        _render(result);
        _updateStats(result);
        _renderLegend(result);
        if (_pendingFocus) {
            var focusId = _pendingFocus;
            _pendingFocus = null;
            var focusNode = _findNodeByObject(focusId);
            if (focusNode) _selectNode(focusNode);
        }
        var filterPanel = document.getElementById('semantic-relation-filter');
        if (filterPanel && filterPanel.style.display !== 'none') _renderFilterPanel();
        if (_pathMode) _pathHint(t('graph.semantic.pathStart'));
        var pct = document.getElementById('semantic-graph-zoom-percent');
        if (pct) pct.textContent = '100%';
    }).catch(function(err) {
        _state.loading = false;
        if (loading) loading.style.display = 'none';
        _showEmpty('加载失败: ' + (err && err.message ? err.message : String(err)));
    });
}

function zoomBy(factor: any) {
    if (!_svg || !_zoom) return;
    _svg.transition().duration(150).call(_zoom.scaleBy, factor);
}

function zoomReset() {
    if (!_svg || !_zoom) return;
    _svg.transition().duration(150).call(_zoom.transform, window.d3.zoomIdentity);
}

function refresh() {
    var limitEl = document.getElementById('semantic-graph-limit') as HTMLInputElement | null;
    var scopeEl = document.getElementById('semantic-graph-scope') as HTMLSelectElement | null;
    var docsEl = document.getElementById('semantic-graph-docs') as HTMLInputElement | null;
    var shareEl = document.getElementById('semantic-graph-min-share') as HTMLInputElement | null;
    if (limitEl) _state.limit = parseInt(limitEl.value, 10) || 80;
    if (scopeEl) _state.scope = scopeEl.value || 'auto';
    if (docsEl) _state.includeDocs = !!docsEl.checked;
    if (shareEl) _state.minShare = parseInt(shareEl.value, 10) || 2;
    load();
}

function setModeActive(active: any) {
    var container = _container();
    var controls = document.getElementById('graph-semantic-controls');
    if (container) container.style.display = active ? 'block' : 'none';
    if (controls) controls.style.display = active ? 'flex' : 'none';
    if (active) {
        refresh();
    } else {
        _setPathMode(false);
        toggleRelationFilter(false);
        togglePendingPanel(false);
        _hideNeighbors();
        _clearSvg();
        var body = _graphBody();
        if (body) body.querySelectorAll('#semantic-graph-container').forEach(function(el) { (el as HTMLElement).style.display = 'none'; });
    }
}

window.SemanticGraphModule = {
    load: load,
    refresh: refresh,
    zoomIn: function() { zoomBy(1.3); },
    zoomOut: function() { zoomBy(1 / 1.3); },
    zoomReset: zoomReset,
    setModeActive: setModeActive,
    togglePathMode: togglePathMode,
    toggleRelationFilter: toggleRelationFilter,
    togglePendingPanel: togglePendingPanel,
    locateObject: locateObject,
    clearCenter: clearCenter,
    cycleLayout: cycleLayout,
    exportSvg: exportSvg,
    exportPng: exportPng,
    isActive: function() { return (window.AppState && window.AppState.graphMode === 'semantic') || false; }
};

window.semanticGraphTogglePathMode = togglePathMode;
window.semanticGraphToggleRelationFilter = toggleRelationFilter;
window.semanticGraphFilterAll = setAllTypes;
window.semanticGraphTogglePending = togglePendingPanel;
window.semanticGraphCycleLayout = cycleLayout;
window.semanticGraphExportSvg = exportSvg;
window.semanticGraphExportPng = exportPng;

})();
