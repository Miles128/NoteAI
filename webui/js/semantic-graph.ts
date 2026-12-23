// ============================================================================
// semantic-graph.ts —— 语义关系星云图（实体/概念/文档共现网络）
// 职责：语义图谱模式下的 D3 渲染、物理布局编排、scope 控件、缩放交互与点击导航。
// 对外：window.SemanticGraphModule
//   数据:  load / refresh
//   交互:  zoomIn / zoomOut / zoomReset / setModeActive
// 依赖（调用时动态读取，无加载期耦合）：
//   window.api.getSemanticGraphData、window.AppState、window.t
//   window.SemanticWorkbenchModule.openObject、window.TreeModule.selectFile
// 布局 / 几何 / 标签纯函数拆至 semantic-graph-layout.ts。
// ============================================================================
import {
    SemanticLayoutMode,
    SemanticLabelMode,
    SemanticLayoutConfig,
    loadSemanticLayoutConfig,
    saveSemanticLayoutConfig,
    semanticNodeRadius,
    semanticEdgeWidth,
    semanticBaseEdgeOpacity,
    semanticEdgePath,
    semanticFitTransform,
    buildSemanticSimulation,
    computeAutoLabels,
    computeFocusLabelSet,
    setSemanticNodeScale,
    semanticShortName,
    semanticLabelFontSize,
    semanticIsHubLabel,
    endId,
} from './semantic-graph-layout';

// ============================================================================
// 类型声明
// window.d3 在 globals.d.ts 中未做具体类型声明，这里只声明本模块用到的 d3 子集，
// 让选择集 / 缩放 / 力导向等中间值有真实类型（不引入 d3 类型包）。
// ============================================================================

/** d3 transition（本模块只用 duration / call 链） */
interface SemanticGraphTransition {
    duration(ms: number): SemanticGraphTransition;
    call(fn: unknown, ...args: unknown[]): SemanticGraphTransition;
}

/** d3 selection 的最小接口 */
interface SemanticGraphSelection {
    append(name: string): SemanticGraphSelection;
    select(selector: string): SemanticGraphSelection;
    selectAll(selector: string): SemanticGraphSelection;
    data(values: unknown): SemanticGraphSelection;
    enter(): SemanticGraphSelection;
    each(fn: (this: unknown, d: never) => void): SemanticGraphSelection;
    attr(name: string): string | null;
    attr(name: string, value: unknown): SemanticGraphSelection;
    style(name: string, value: unknown): SemanticGraphSelection;
    text(value: unknown): SemanticGraphSelection;
    on(type: string, listener: ((...args: never[]) => unknown) | null): SemanticGraphSelection;
    call(fn: unknown, ...args: unknown[]): SemanticGraphSelection;
    transition(): SemanticGraphTransition;
    remove(): SemanticGraphSelection;
    node(): Element | null;
}

/** d3 zoom behavior（只作为 selection.call 的参数与 scaleBy/transform 的宿主） */
interface SemanticGraphZoom {
    scaleExtent(values: [number, number]): SemanticGraphZoom;
    on(type: string, listener: ((...args: never[]) => unknown) | null): SemanticGraphZoom;
    scaleBy(...args: never[]): unknown;
    transform(...args: never[]): unknown;
}

/** d3 force：布局阶段按名字取回 link 力并调参 */
interface SemanticGraphForce {
    distance(value: number): SemanticGraphForce;
    strength(value: number): SemanticGraphForce;
}

/** d3 force simulation（本模块只用 stop / force） */
interface SemanticGraphSimulation {
    stop(): void;
    force(name: string): SemanticGraphForce | null | undefined;
    force(name: string, force: unknown): SemanticGraphSimulation;
}

/** 关系类型条目（后端 describe_relation_types 序列化，13 类单一事实源） */
interface SemanticRelationType {
    code: string;
    label?: string;
    dimension?: string;
    pending?: boolean;
    directed?: boolean;
}

/** 关系维度的边样式 */
interface SemanticDimensionStyle {
    color: string;
    dash: string | null;
}

/** 图谱节点（entity / concept / doc 共用，字段按 kind 出现） */
interface SemanticGraphNode {
    id: string;
    kind?: string;
    name?: string;
    object_id?: string;
    entity_type?: string;
    topic?: string;
    path?: string;
    count?: number;
    confidence?: number;
    description?: string;
    x?: number;
    y?: number;
    fx?: number | null;
    fy?: number | null;
    vx?: number;
    vy?: number;
    index?: number;
    weight?: number;
    _deg?: number;
    _autoLabel?: boolean;
    _dragging?: boolean;
}

/** 图谱边：端点可能是 id 字符串，也可能已被力导向替换成节点对象 */
interface SemanticGraphEdge {
    source: string | SemanticGraphNode;
    target: string | SemanticGraphNode;
    relation_type: string;
    weight?: number;
    pending?: boolean;
    pending_ids?: string[];
    _curve?: number;
    _arrow?: boolean;
}

/** get_semantic_graph_data 的返回（前端只读取 nodes / edges） */
interface SemanticGraphData {
    nodes?: SemanticGraphNode[];
    edges?: SemanticGraphEdge[];
}

/** get_semantic_graph_data 的返回信封 */
interface SemanticGraphDataResult extends SemanticGraphData {
    success?: boolean;
    message?: string;
}

/** 力导向接管后的边：端点已被 d3 替换成节点对象 */
interface SemanticGraphLink extends SemanticGraphEdge {
    source: SemanticGraphNode;
    target: SemanticGraphNode;
}

/** get_semantic_path 返回路径上的一条边（端点是 object_id） */
interface SemanticGraphPathHop {
    source?: string;
    target?: string;
}

/** get_semantic_path 的返回 */
interface SemanticGraphPathResult {
    success?: boolean;
    message?: string;
    path?: {
        nodes?: SemanticGraphNode[];
        edges: SemanticGraphPathHop[];
        length: number;
    };
}

/** export_semantic_graph 的返回 */
interface SemanticGraphExportResult {
    success?: boolean;
    message?: string;
    path?: string;
}

/** get_semantic_graph_data 的请求参数 */
interface SemanticGraphRequest {
    scope: string;
    limit: number;
    include_docs: boolean;
    filter?: string;
    center_id?: string;
}

/** 节点的关系构成（tooltip 的「关系构成」行） */
interface SemanticRelationBreakdown {
    code: string;
    weight: number;
}

/** 邻居条目里的一条关系 */
interface SemanticRelationRef {
    relation_type: string;
    direction?: string;
    edge_status?: string;
    evidence_text?: string;
}

/** get_semantic_neighbors 的邻居条目 */
interface SemanticNeighbor {
    id: string;
    name?: string;
    kind?: string;
    path?: string;
    relations?: SemanticRelationRef[];
}

/** get_semantic_neighbors 的请求参数 */
interface SemanticNeighborsRequest {
    object_id: string;
    include_pending: boolean;
    limit: number;
    relation_types?: string[];
}

/** get_semantic_neighbors 的返回 */
interface SemanticNeighborsResult {
    success?: boolean;
    message?: string;
    neighbors?: SemanticNeighbor[];
}

/** list_semantic_pending_relations 的条目（source / target 为对象摘要） */
interface SemanticPendingRelation {
    id: string;
    source: { name: string };
    target: { name: string };
    relation_type: string;
    confidence?: number;
    evidence_text?: string;
    doc_title?: string;
    doc_path?: string;
}

/** update_semantic_relation_status 的返回 */
interface SemanticMutationResult {
    success?: boolean;
    message?: string;
}

(function() { 'use strict';

var _state = {
    scope: 'auto',          // auto | all | doc
    limit: 80,
    includeDocs: false,
    loading: false,
    error: null,
    data: null,
    // 关系类型过滤：{code: true} 表示该类型被隐藏（PRD §10.3 图例 + 多选过滤）。
    hiddenTypes: {} as Record<string, boolean>,
    relationTypes: null as SemanticRelationType[] | null,
    // 双击节点展开一跳：以该对象为中心并入邻居。
    centerId: '',
    // 宏观布局：force（紧凑星云）| hierarchy（分层）| cluster（主题聚类）| category（类别分组）。
    layout: 'force' as SemanticLayoutMode
};

var _layoutConfig: SemanticLayoutConfig = loadSemanticLayoutConfig();
var _renderNodes: SemanticGraphNode[] = [];
var _renderLinks: SemanticGraphEdge[] = [];
var _renderWidth = 800;
var _renderHeight = 560;
var _dragBehavior: any = null;
var _data: SemanticGraphData | null = null;
var _typeMap: Record<string, SemanticRelationType> = {};
var _selectedNode: SemanticGraphNode | null = null;
var _hoverNode: SemanticGraphNode | null = null;
var _pendingFocus: string | null = null;
var _svg: SemanticGraphSelection | null = null;
var _simulation: SemanticGraphSimulation | null = null;
var _zoom: SemanticGraphZoom | null = null;
var _rootG: SemanticGraphSelection | null = null;
var _hullsG: SemanticGraphSelection | null = null;
var _nodesG: SemanticGraphSelection | null = null;
var _edgesG: SemanticGraphSelection | null = null;
var _edgeHitG: SemanticGraphSelection | null = null;
var _linkEls: SemanticGraphSelection | null = null;
var _edgeHitEls: SemanticGraphSelection | null = null;
var _nodeEls: SemanticGraphSelection | null = null;
var _hullItems: Array<{
    key: string;
    nodes: SemanticGraphNode[];
    bbox: { x1: number; y1: number; x2: number; y2: number } | null;
    rect: SemanticGraphSelection;
    label: SemanticGraphSelection;
}> = [];
// 两节点路径模式：依次点击起点、终点后高亮最短路（PRD §10.3）。
var _pathMode = false;
var _pathStart: SemanticGraphNode | null = null;
var _pathHighlight: { nodeIds: Record<string, boolean>; hops: SemanticGraphPathHop[] } | null = null;
var _tooltipTimer: number | null = null;
var _currentZoomK = 1;
var _resizeObserver: ResizeObserver | null = null;
var _resizeTimer: number | null = null;

var _PATH_COLOR = '#e85d3a';

// 主题感知颜色全部走 CSS 自定义属性（variables.css 中定义 dark / light / paper 三套），
// 避免 JS 硬编码导致主题切换或导出时颜色不一致。
var _DIMENSION_ORDER = ['层级', '功能', '时序', '对比', '结构', '演化'];
var _DIMENSION_DASH: Record<string, string | null> = {
    '层级': null,
    '功能': null,
    '时序': null,
    '对比': '5 3',
    '结构': '2 3',
    '演化': '7 3'
};
var _DIMENSION_TOKEN: Record<string, string> = {
    '层级': '--graph-edge-hierarchy',
    '功能': '--graph-edge-function',
    '时序': '--graph-edge-sequence',
    '对比': '--graph-edge-contrast',
    '结构': '--graph-edge-structure',
    '演化': '--graph-edge-evolution'
};
var _DIMENSION_FALLBACK: Record<string, string> = {
    '层级': '#7AA2D6',
    '功能': '#5FBF8B',
    '时序': '#E0A65A',
    '对比': '#D985A6',
    '结构': '#8D97A8',
    '演化': '#A68CE8'
};
var _ENTITY_TOKEN: Record<string, string> = {
    product: '--graph-node-entity-product',
    artifact: '--graph-node-entity-artifact',
    model: '--graph-node-entity-model',
    organization: '--graph-node-entity-organization',
    person: '--graph-node-entity-person',
    protocol: '--graph-node-entity-protocol',
    other: '--graph-node-entity-other'
};

function _cssVar(token: string, fallback: string) {
    return 'var(' + token + ', ' + fallback + ')';
}
var _DIMENSION_I18N: Record<string, string> = {
    '层级': 'graph.dimension.hierarchy',
    '功能': 'graph.dimension.function',
    '时序': 'graph.dimension.sequence',
    '对比': 'graph.dimension.contrast',
    '结构': 'graph.dimension.structure',
    '演化': 'graph.dimension.evolution'
};
var _FALLBACK_DIMENSION = '结构';

function t(key: string, params?: Record<string, string | number>) {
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

function _buildRequest(): SemanticGraphRequest {
    var scope = _resolveScope();
    var req: SemanticGraphRequest = {
        scope: scope,
        limit: _state.limit,
        include_docs: _state.includeDocs
    };
    var currentPath = _currentFilePath();
    if (scope !== 'all' && currentPath) {
        req.filter = currentPath;
    }
    if (_state.centerId) req.center_id = _state.centerId;
    return req;
}

function _nodeColor(d: SemanticGraphNode) {
    if (d.kind === 'concept') return _cssVar('--graph-node-concept', '#B29AF7');
    if (d.kind === 'doc') return _cssVar('--graph-node-doc', '#909CB0');
    var key = d.entity_type && _ENTITY_TOKEN[d.entity_type] ? d.entity_type : 'other';
    return _cssVar(_ENTITY_TOKEN[key], '#7A9CC6');
}

function _nodeLabelFill(d: SemanticGraphNode) {
    if (d.kind === 'doc') return _cssVar('--graph-node-label-doc', '#8b8f94');
    if (semanticIsHubLabel(d)) return _cssVar('--graph-node-label-hub', '#eef0f3');
    return _cssVar('--graph-node-label', '#c6ccd5');
}

// ---- 关系类型（13 类单一事实源，后端 describe_relation_types 序列化）----

function _typeLabel(item: SemanticRelationType | null | undefined) {
    if (!item) return '';
    var key = 'graph.relation.' + item.code;
    var label = t(key);
    return label === key ? (item.label || item.code) : label;
}

function _dimensionColor(dimension?: string) {
    var dim = dimension && _DIMENSION_TOKEN[dimension] ? dimension : _FALLBACK_DIMENSION;
    return _cssVar(_DIMENSION_TOKEN[dim], _DIMENSION_FALLBACK[dim]);
}

function _dimensionDash(dimension?: string) {
    if (!dimension) return null;
    return _DIMENSION_DASH[dimension] !== undefined ? _DIMENSION_DASH[dimension] : null;
}

function _edgeColor(edge: SemanticGraphEdge | null | undefined) {
    var item = edge ? _typeMap[edge.relation_type] : null;
    return _dimensionColor(item ? item.dimension : _FALLBACK_DIMENSION);
}

function _edgeDash(edge: SemanticGraphEdge | null | undefined) {
    if (!edge) return null;
    if (edge.pending) return '4 3';
    var item = _typeMap[edge.relation_type];
    return _dimensionDash(item ? item.dimension : _FALLBACK_DIMENSION);
}

function _setRelationTypes(types: SemanticRelationType[]) {
    _state.relationTypes = types && types.length ? types : null;
    _typeMap = {};
    (types || []).forEach(function(item: SemanticRelationType) { _typeMap[item.code] = item; });
}

// 数据里出现但类型清单缺失的边（历史数据），以结构维度兜底并补进过滤面板。
function _mergeObservedTypes(data: SemanticGraphData | null) {
    if (!_state.relationTypes) return;
    (data && data.edges ? data.edges : []).forEach(function(e: SemanticGraphEdge) {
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
    return window.api.getSemanticRelationTypes().then(function(res: { success?: boolean; types?: SemanticRelationType[] }) {
        var types = (res && res.success && res.types) || [];
        _setRelationTypes(types);
        return types;
    }).catch(function() { return []; });
}

function _relationTypes(): SemanticRelationType[] {
    if (_state.relationTypes && _state.relationTypes.length) return _state.relationTypes;
    // RPC 未就绪时的兜底：从当前数据里出现的边类型推导。
    var seen: Record<string, SemanticRelationType> = {};
    ((_data && _data.edges) || []).forEach(function(e: SemanticGraphEdge) {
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
function _visibleGraph(data: SemanticGraphData | null) {
    var links = ((data && data.edges) || []).filter(function(e: SemanticGraphEdge) {
        return !_state.hiddenTypes[e.relation_type];
    });
    var filtering = _hasHiddenTypes();
    var endpoints: Record<string, boolean> = {};
    links.forEach(function(e: SemanticGraphEdge) {
        endpoints[String(e.source)] = true;
        endpoints[String(e.target)] = true;
    });
    var nodes = ((data && data.nodes) || []).filter(function(n: SemanticGraphNode) {
        return !filtering || !!endpoints[n.id];
    });
    return { links: links, nodes: nodes, filtering: filtering };
}

function _nodeRadius(d: SemanticGraphNode) {
    return semanticNodeRadius(d);
}

function _edgeWidth(d: SemanticGraphEdge) {
    return semanticEdgeWidth(d.weight);
}

function _edgeOpacity(d: SemanticGraphEdge) {
    return semanticBaseEdgeOpacity(d);
}

function _nodeFontSize(d: SemanticGraphNode) {
    return semanticLabelFontSize(d) + 'px';
}

function _displayName(d: SemanticGraphNode) {
    return semanticShortName(d.name || d.id, 11);
}

function _nodeRelationBreakdown(d: SemanticGraphNode): SemanticRelationBreakdown[] {
    if (!_data || !d || !d.id) return [];
    var counts: Record<string, number> = {};
    (_data.edges || []).forEach(function(e: SemanticGraphEdge) {
        if (_state.hiddenTypes[e.relation_type]) return;
        if (e.source !== d.id && e.target !== d.id) return;
        counts[e.relation_type] = (counts[e.relation_type] || 0) + (e.weight || 1);
    });
    return Object.keys(counts)
        .map(function(code) { return { code: code, weight: counts[code] }; })
        .sort(function(a, b) { return b.weight - a.weight; })
        .slice(0, 6);
}

function _nodeTooltip(d: SemanticGraphNode) {
    var lines: string[] = [];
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
        breakdown.forEach(function(item: SemanticRelationBreakdown) {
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
    _hideTooltip();
    _applyFocus();
}

function _bindNeighborPanel() {
    var panel = _neighborPanel();
    if (!panel || panel.dataset.bound === '1') return;
    panel.dataset.bound = '1';
    var closeBtn = document.getElementById('semantic-neighbor-close');
    if (closeBtn) closeBtn.addEventListener('click', function() { _hideNeighbors(); });
    var openBtn = document.getElementById('semantic-neighbor-open');
    if (openBtn) openBtn.addEventListener('click', function() {
        var selected = _selectedNode;
        if (selected && _isObjectKind(selected.kind)) _openInWorkbench(selected.kind, selected.object_id);
    });
    var expandBtn = document.getElementById('semantic-neighbor-expand');
    if (expandBtn) expandBtn.addEventListener('click', function() {
        var selected = _selectedNode;
        if (selected) _expandAround(selected);
    });
    var resetBtn = document.getElementById('semantic-neighbor-reset');
    if (resetBtn) resetBtn.addEventListener('click', function() { clearCenter(); });
}

function _directionArrow(relations: SemanticRelationRef[]) {
    var hasOut = relations.some(function(r: SemanticRelationRef) { return r.direction === 'out'; });
    var hasIn = relations.some(function(r: SemanticRelationRef) { return r.direction === 'in'; });
    if (hasOut && hasIn) return '↔';
    return hasIn ? '←' : '→';
}

function _findNodeByObject(objectId?: string) {
    var nodes = (_data && _data.nodes) || [];
    for (var i = 0; i < nodes.length; i++) {
        if (nodes[i].kind !== 'doc' && nodes[i].object_id === objectId) return nodes[i];
    }
    return null;
}

// 工作台只接受 entity / concept 两类对象（doc 节点没有语义对象页）。
function _isObjectKind(kind: string | undefined): kind is 'entity' | 'concept' {
    return kind === 'entity' || kind === 'concept';
}

function _openInWorkbench(kind: 'entity' | 'concept', objectId?: string) {
    if (!objectId) return;
    if (window.SemanticWorkbenchModule && window.SemanticWorkbenchModule.openObject) {
        window.SemanticWorkbenchModule.openObject(kind, objectId);
    }
}

function _selectNode(d: SemanticGraphNode) {
    _selectedNode = d;
    _applyFocus();
    if (d.kind === 'entity' || d.kind === 'concept') _showNeighbors(d);
}

function _navigateNeighbor(nb: SemanticNeighbor) {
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

function _renderNeighbors(listEl: HTMLElement, neighbors: SemanticNeighbor[]) {
    if (!neighbors.length) {
        var empty = document.createElement('div');
        empty.className = 'semantic-neighbor-empty';
        empty.textContent = t('graph.semantic.neighborEmpty');
        listEl.appendChild(empty);
        return;
    }
    neighbors.forEach(function(nb: SemanticNeighbor) {
        var relations = nb.relations || [];
        var main = document.createElement('button');
        main.type = 'button';
        main.className = 'semantic-neighbor-main';

        var nameRow = document.createElement('span');
        nameRow.className = 'semantic-neighbor-name';
        var arrow = document.createElement('span');
        arrow.className = 'semantic-neighbor-arrow';
        arrow.textContent = _directionArrow(relations);
        var labelSpan = document.createElement('span');
        labelSpan.className = 'semantic-neighbor-label';
        labelSpan.textContent = nb.name || nb.id;
        nameRow.appendChild(arrow);
        nameRow.appendChild(labelSpan);

        var meta = document.createElement('span');
        meta.className = 'semantic-neighbor-meta';
        meta.textContent = relations.map(function(r: SemanticRelationRef) {
            return _typeLabel(_typeMap[r.relation_type] || { code: r.relation_type });
        }).join(' / ');
        if (relations.some(function(r: SemanticRelationRef) { return r.edge_status === 'pending'; })) {
            var badge = document.createElement('span');
            badge.className = 'semantic-neighbor-badge';
            badge.textContent = t('graph.semantic.pendingBadge');
            meta.appendChild(document.createTextNode(' '));
            meta.appendChild(badge);
        }

        main.appendChild(nameRow);
        main.appendChild(meta);

        var evidence = relations.filter(function(r: SemanticRelationRef) { return r.evidence_text; })[0];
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

function _degreeOfId(id: string) {
    var count = 0;
    _renderLinks.forEach(function(l: SemanticGraphEdge) {
        if (endId(l.source) === id || endId(l.target) === id) count++;
    });
    return count;
}

function _fillDetailMeta(d: SemanticGraphNode) {
    var titleEl = document.getElementById('semantic-neighbor-title');
    var subtitleEl = document.getElementById('semantic-neighbor-subtitle');
    var descEl = document.getElementById('semantic-detail-desc');
    var metricsEl = document.getElementById('semantic-detail-metrics');
    var bdWrap = document.getElementById('semantic-detail-breakdown-wrap');
    var bdEl = document.getElementById('semantic-detail-breakdown');
    var bdCountEl = document.getElementById('semantic-detail-breakdown-count');
    var neighborCountEl = document.getElementById('semantic-neighbor-count');
    if (titleEl) titleEl.textContent = d.name || d.id;
    if (subtitleEl) {
        var sub = _nodeKindLabel(d.kind);
        if (d.kind === 'entity' && d.entity_type) sub += ' · ' + d.entity_type;
        if (d.kind !== 'doc' && d.topic) sub += ' · ' + d.topic;
        subtitleEl.textContent = sub;
    }
    if (descEl) {
        descEl.textContent = d.description || '';
        descEl.hidden = !d.description;
    }
    if (metricsEl) {
        var count = Number(d.count) || 0;
        var conf = (typeof d.confidence === 'number' && d.confidence > 0)
            ? Math.round(d.confidence * 100) + '%'
            : '—';
        var deg = typeof d._deg === 'number' ? d._deg : _degreeOfId(d.id);
        metricsEl.innerHTML =
            '<div><b>' + count + '</b><span>' + _escHtml(t('graph.semantic.mentionShort')) + '</span></div>' +
            '<div><b>' + _escHtml(conf) + '</b><span>' + _escHtml(t('graph.semantic.confidence')) + '</span></div>' +
            '<div><b>' + deg + '</b><span>' + _escHtml(t('graph.semantic.degreeShort')) + '</span></div>';
    }
    if (neighborCountEl) neighborCountEl.textContent = '';
    if (bdWrap && bdEl) {
        var breakdown = _localBreakdown(d).slice(0, 6);
        if (!breakdown.length) {
            bdWrap.hidden = true;
            bdEl.innerHTML = '';
        } else {
            var maxWeight = Math.max.apply(null, breakdown.map(function(b) { return b.weight; })) || 1;
            var html = '';
            breakdown.forEach(function(item) {
                var color = _dimensionColor(_typeDimension(item.code));
                var pct = Math.max(4, Math.round((item.weight / maxWeight) * 100));
                html += '<div class="semantic-detail-bd-row">' +
                    '<span class="semantic-detail-bd-swatch" style="background:' + color + '"></span>' +
                    '<span class="semantic-detail-bd-label">' + _escHtml(_typeLabel(_typeMap[item.code] || { code: item.code })) + '</span>' +
                    '<span class="semantic-detail-bd-track"><i style="width:' + pct + '%;background:' + color + '"></i></span>' +
                    '<span class="semantic-detail-bd-val">' + item.weight + '</span></div>';
            });
            bdEl.innerHTML = html;
            bdWrap.hidden = false;
            if (bdCountEl) bdCountEl.textContent = String(breakdown.length);
        }
    }
}

function _showNeighbors(d: SemanticGraphNode) {
    if (!d || !d.object_id || (d.kind !== 'entity' && d.kind !== 'concept')) return;
    var panel = _neighborPanel();
    var listEl = document.getElementById('semantic-neighbor-list');
    if (!panel || !listEl) return;
    var list: HTMLElement = listEl;
    _selectedNode = d;
    togglePendingPanel(false);
    panel.style.display = 'flex';
    _fillDetailMeta(d);
    var resetBtn = document.getElementById('semantic-neighbor-reset');
    if (resetBtn) resetBtn.style.display = _state.centerId ? '' : 'none';
    list.textContent = '';
    var loading = document.createElement('div');
    loading.className = 'semantic-neighbor-empty';
    loading.textContent = t('common.loading');
    list.appendChild(loading);
    if (!window.api || !window.api.getSemanticNeighbors) return;

    var req: SemanticNeighborsRequest = { object_id: d.object_id, include_pending: true, limit: 50 };
    var activeTypes = _relationTypes()
        .filter(function(item: SemanticRelationType) { return !_state.hiddenTypes[item.code]; })
        .map(function(item: SemanticRelationType) { return item.code; });
    if (_state.relationTypes && activeTypes.length) req.relation_types = activeTypes;

    window.api.getSemanticNeighbors(req).then(function(result: SemanticNeighborsResult) {
        if (_selectedNode !== d) return;
        list.textContent = '';
        if (!result || !result.success) throw new Error((result && result.message) || t('common.unknownError'));
        var neighbors = result.neighbors || [];
        _renderNeighbors(list, neighbors);
        var neighborCountEl = document.getElementById('semantic-neighbor-count');
        if (neighborCountEl) neighborCountEl.textContent = String(neighbors.length);
    }).catch(function(err: Error) {
        if (_selectedNode !== d) return;
        list.textContent = '';
        var errorEl = document.createElement('div');
        errorEl.className = 'semantic-neighbor-empty';
        errorEl.textContent = String((err && err.message) || err);
        list.appendChild(errorEl);
    });
}

// 双击：以该节点为中心展开一跳邻居（后端 center_id 并入）。
function _expandAround(d: SemanticGraphNode) {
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
function locateObject(kind: string, objectId: string) {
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

function _renderPendingItems(list: HTMLElement, items: SemanticPendingRelation[]) {
    if (!items.length) {
        var empty = document.createElement('div');
        empty.className = 'semantic-pending-empty';
        empty.textContent = t('graph.semantic.pendingEmpty');
        list.appendChild(empty);
        return;
    }
    items.forEach(function(item: SemanticPendingRelation) {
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
    list.querySelectorAll<HTMLElement>('.semantic-pending-item').forEach(function(el) {
        var relationId = el.dataset.relationId;
        if (!relationId || ids.indexOf(relationId) < 0) return;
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
    return window.api.listSemanticPendingRelations({ limit: 200 }).then(function(result: {
        success?: boolean;
        message?: string;
        items?: SemanticPendingRelation[];
        meta?: { total?: number };
    }) {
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
    }).catch(function(err: Error) {
        list.textContent = '';
        var errorEl = document.createElement('div');
        errorEl.className = 'semantic-pending-empty';
        errorEl.textContent = String((err && err.message) || err);
        list.appendChild(errorEl);
    });
}

function _updateRelation(relationId: string | undefined, status: string) {
    if (!relationId || !window.api || !window.api.updateSemanticRelationStatus) return;
    window.api.updateSemanticRelationStatus(relationId, status).then(function(res: SemanticMutationResult) {
        if (!res || !res.success) throw new Error((res && res.message) || t('common.unknownError'));
        if (window.ToastModule) window.ToastModule.success(t('graph.semantic.pendingUpdated'));
        refreshPendingList();
        load();
    }).catch(function(err: Error) {
        if (window.ToastModule) window.ToastModule.error(String((err && err.message) || err));
    });
}

function togglePendingPanel(force?: boolean) {
    var panel = _pendingPanel();
    if (!panel) return;
    var open = typeof force === 'boolean' ? force : panel.style.display === 'none';
    panel.style.display = open ? 'flex' : 'none';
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
    list.addEventListener('click', function(evt: MouseEvent) {
        var target = evt.target as HTMLElement;
        var btn = target.closest<HTMLElement>('[data-action]');
        var item = target.closest<HTMLElement>('.semantic-pending-item');
        if (!btn || !item) return;
        _updateRelation(item.dataset.relationId, btn.dataset.action === 'accept' ? 'active' : 'rejected');
    });
}

// 图上点击 pending 边：打开治理面板并定位到对应关系。
function _showPendingForEdge(edge: SemanticGraphEdge) {
    _pendingFocusIds = edge.pending_ids || [];
    togglePendingPanel(true);
}

function _updateLayoutLabel() {
    var btn = document.getElementById('semantic-graph-layout-btn');
    if (!btn) return;
    var label = btn.querySelector('span') || btn;
    label.textContent = t('graph.semantic.layout.' + _state.layout);
    btn.classList.toggle('active', _state.layout !== 'force');
}

function cycleLayout() {
    var order: SemanticLayoutMode[] = ['force', 'hierarchy', 'cluster', 'category'];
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

function _themeBgColor() {
    try {
        var bg = window.getComputedStyle(document.documentElement).getPropertyValue('--bg').trim();
        if (bg) return bg;
        var bodyBg = window.getComputedStyle(document.body).backgroundColor;
        if (bodyBg && bodyBg !== 'rgba(0, 0, 0, 0)') return bodyBg;
    } catch (_e) { /* 忽略 */ }
    return '#ffffff';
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
        var cloneEl = clones[i] as Element;
        ['fill', 'stroke'].forEach(function(attr: string) {
            var v = cloneEl.getAttribute(attr);
            if (v && v.indexOf('var(') >= 0) {
                cloneEl.setAttribute(attr, attr === 'fill' ? cs.fill : cs.stroke);
            }
        });
        cloneEl.setAttribute(
            'style',
            'font-family:' + cs.fontFamily +
            ';font-size:' + cs.fontSize +
            ';font-weight:' + cs.fontWeight +
            ';fill:' + cs.fill +
            ';fill-opacity:' + cs.fillOpacity +
            ';stroke:' + cs.stroke +
            ';stroke-width:' + cs.strokeWidth +
            ';stroke-opacity:' + cs.strokeOpacity +
            ';stroke-dasharray:' + cs.strokeDasharray +
            ';stroke-linecap:' + cs.strokeLinecap +
            ';stroke-linejoin:' + cs.strokeLinejoin +
            ';paint-order:' + cs.paintOrder +
            ';text-anchor:' + cs.textAnchor +
            ';opacity:' + cs.opacity +
            ';display:' + cs.display +
            ';visibility:' + cs.visibility
        );
    }
    var size = _svgSize();
    var rect = document.createElementNS('http://www.w3.org/2000/svg', 'rect');
    rect.setAttribute('x', '0');
    rect.setAttribute('y', '0');
    rect.setAttribute('width', String(size.width));
    rect.setAttribute('height', String(size.height));
    rect.setAttribute('fill', _themeBgColor());
    clone.insertBefore(rect, clone.firstChild);
    return '<?xml version="1.0" encoding="UTF-8"?>\n' + new XMLSerializer().serializeToString(clone);
}

function _saveExport(content: string, format: string) {
    if (!content || !window.api || !window.api.exportSemanticGraph) return;
    window.api.exportSemanticGraph({ content: content, format: format, name: 'semantic-graph' })
        .then(function(res: SemanticGraphExportResult) {
            if (!res || !res.success) throw new Error((res && res.message) || t('common.unknownError'));
            if (window.ToastModule) window.ToastModule.success(t('graph.semantic.exported'));
            if (window.api.revealInFinder && res.path) {
                window.api.revealInFinder(res.path).catch(function() {});
            }
        })
        .catch(function(err: Error) {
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
            ctx.fillStyle = _themeBgColor();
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
    _rootG = _hullsG = _nodesG = _edgesG = _edgeHitG = null;
    _linkEls = _edgeHitEls = _nodeEls = null;
    _hullItems = [];
    _pathStart = null;
    _pathHighlight = null;
    _hoverNode = null;
    _currentZoomK = 1;
    _hideTooltip();
    _zoom = null;
    _renderNodes = [];
    _renderLinks = [];
    _dragBehavior = null;
}

function _updatePositions() {
    if (_nodeEls) {
        _nodeEls.attr('transform', function(d: SemanticGraphNode) { return 'translate(' + d.x + ',' + d.y + ')'; });
    }
    if (_linkEls) {
        _linkEls.attr('d', function(d: SemanticGraphEdge) { return semanticEdgePath(d); });
    }
    if (_edgeHitEls) {
        _edgeHitEls.attr('d', function(d: SemanticGraphEdge) { return semanticEdgePath(d); });
    }
    _updateHulls();
}

function _fitView(animated?: boolean) {
    if (!_svg || !_zoom || !_renderNodes.length) return;
    var hullBoxes: Array<{ x1: number; y1: number; x2: number; y2: number }> = [];
    _hullItems.forEach(function(item) {
        if (item.bbox) hullBoxes.push(item.bbox);
    });
    var tr = semanticFitTransform(_renderNodes, _renderWidth, _renderHeight, {
        includesLabels: _layoutConfig.labelMode !== 'none',
        hulls: hullBoxes
    });
    if (animated) {
        _svg.transition().duration(420).call(_zoom.transform, tr);
    } else {
        _svg.call(_zoom.transform, tr);
    }
}

function _attachSemanticDrag(nodeEls: SemanticGraphSelection, simulation: any) {
    if (!window.d3 || !window.d3.drag) return;
    _dragBehavior = window.d3.drag()
        .on('start', function(ev: any, d: SemanticGraphNode) {
            if (ev.sourceEvent) ev.sourceEvent.stopPropagation();
            if (!simulation) return;
            d._dragging = true;
            d.fx = d.x;
            d.fy = d.y;
            simulation.alphaTarget(0.12);
            simulation.alpha(0.32).restart();
        })
        .on('drag', function(ev: any, d: SemanticGraphNode) {
            d.fx = ev.x;
            d.fy = ev.y;
            d.x = ev.x;
            d.y = ev.y;
            if (!simulation) _updatePositions();
        })
        .on('end', function(ev: any, d: SemanticGraphNode) {
            if (simulation) simulation.alphaTarget(0);
            d.fx = ev.x;
            d.fy = ev.y;
            d._dragging = false;
        });
    nodeEls.call(_dragBehavior);
}

var _densityTimer: number | null = null;
var _nodeSizeTimer: number | null = null;

function _syncSemanticControls() {
    var densityEl = document.getElementById('semantic-graph-density') as HTMLInputElement | null;
    var densityVal = document.getElementById('semantic-graph-density-val');
    var nodeSizeEl = document.getElementById('semantic-graph-node-size') as HTMLInputElement | null;
    var nodeSizeVal = document.getElementById('semantic-graph-node-size-val');
    var labelEl = document.getElementById('semantic-graph-labels') as HTMLSelectElement | null;
    if (densityEl) densityEl.value = String(_layoutConfig.density);
    if (densityVal) densityVal.textContent = String(_layoutConfig.density) + '%';
    if (nodeSizeEl) nodeSizeEl.value = String(Math.round(_layoutConfig.nodeScale * 100));
    if (nodeSizeVal) nodeSizeVal.textContent = Math.round(_layoutConfig.nodeScale * 100) + '%';
    if (labelEl) labelEl.value = _layoutConfig.labelMode;
    setSemanticNodeScale(_layoutConfig.nodeScale);
    _updateLayoutLabel();
}

function _isInsideEl(target: EventTarget | null, selector: string) {
    return !!(target && target instanceof Element && target.closest(selector));
}

function toggleScopeFilter(force?: boolean) {
    var pop = document.getElementById('semantic-scope-popover');
    if (!pop) return;
    var open = typeof force === 'boolean' ? force : pop.hidden;
    pop.hidden = !open;
    if (open) {
        var menu = document.getElementById('semantic-export-menu');
        if (menu) menu.hidden = true;
    }
}

function toggleExportMenu(force?: boolean) {
    var menu = document.getElementById('semantic-export-menu');
    if (!menu) return;
    var open = typeof force === 'boolean' ? force : menu.hidden;
    menu.hidden = !open;
    if (open) {
        var pop = document.getElementById('semantic-scope-popover');
        if (pop) pop.hidden = true;
    }
}

function _zoomToNode(d: SemanticGraphNode) {
    if (!_svg || !_zoom || typeof d.x !== 'number' || typeof d.y !== 'number') return;
    var scale = Math.max(0.9, Math.min(1.6, (_currentZoomK || 1) * 1.05));
    var tr = window.d3.zoomIdentity
        .translate(_renderWidth / 2, _renderHeight / 2)
        .scale(scale)
        .translate(-d.x, -d.y);
    _svg.transition().duration(420).call(_zoom.transform, tr);
}

function _disconnectGraphResize() {
    if (_resizeObserver) {
        _resizeObserver.disconnect();
        _resizeObserver = null;
    }
    if (_resizeTimer !== null) {
        clearTimeout(_resizeTimer);
        _resizeTimer = null;
    }
}

function _observeGraphResize() {
    _disconnectGraphResize();
    var container = _container();
    if (!container || typeof ResizeObserver === 'undefined') return;
    _resizeObserver = new ResizeObserver(function() {
        if (_resizeTimer !== null) clearTimeout(_resizeTimer);
        _resizeTimer = window.setTimeout(function() {
            _resizeTimer = null;
            if (!_data || !_svg) return;
            var c = _container();
            if (!c || !c.clientWidth || !c.clientHeight) return;
            _render(_data);
            _updateStats(_data);
            _renderLegend(_data);
        }, 160);
    });
    _resizeObserver.observe(container);
}

function _bindSemanticControls() {
    var controls = document.getElementById('graph-semantic-controls');
    if (!controls || controls.dataset.semanticBound === '1') return;
    controls.dataset.semanticBound = '1';
    var densityEl = document.getElementById('semantic-graph-density') as HTMLInputElement | null;
    var densityVal = document.getElementById('semantic-graph-density-val');
    if (densityEl) {
        var densityInput = densityEl;
        densityInput.value = String(_layoutConfig.density);
        densityInput.addEventListener('input', function() {
            var v = parseInt(densityInput.value, 10);
            if (!Number.isFinite(v)) v = 78;
            _layoutConfig.density = Math.max(20, Math.min(100, v));
            if (densityVal) densityVal.textContent = String(_layoutConfig.density) + '%';
            if (_densityTimer !== null) {
                clearTimeout(_densityTimer);
                _densityTimer = null;
            }
            _densityTimer = window.setTimeout(function() {
                _densityTimer = null;
                saveSemanticLayoutConfig(_layoutConfig);
                if (_data && _svg) {
                    _render(_data);
                    _updateStats(_data);
                    _renderLegend(_data);
                }
            }, 70);
        });
    }
    var nodeSizeEl = document.getElementById('semantic-graph-node-size') as HTMLInputElement | null;
    var nodeSizeVal = document.getElementById('semantic-graph-node-size-val');
    if (nodeSizeEl) {
        var nodeSizeInput = nodeSizeEl;
        nodeSizeInput.value = String(Math.round(_layoutConfig.nodeScale * 100));
        nodeSizeInput.addEventListener('input', function() {
            var v = parseInt(nodeSizeInput.value, 10);
            if (!Number.isFinite(v)) v = 100;
            var percent = Math.max(50, Math.min(180, v));
            _layoutConfig.nodeScale = percent / 100;
            if (nodeSizeVal) nodeSizeVal.textContent = percent + '%';
            if (_nodeSizeTimer !== null) {
                clearTimeout(_nodeSizeTimer);
                _nodeSizeTimer = null;
            }
            _nodeSizeTimer = window.setTimeout(function() {
                _nodeSizeTimer = null;
                setSemanticNodeScale(_layoutConfig.nodeScale);
                saveSemanticLayoutConfig(_layoutConfig);
                if (_data && _svg) {
                    _render(_data);
                    _updateStats(_data);
                    _renderLegend(_data);
                }
            }, 70);
        });
    }
    var labelEl = document.getElementById('semantic-graph-labels') as HTMLSelectElement | null;
    if (labelEl) {
        var labelSelect = labelEl;
        labelSelect.addEventListener('change', function() {
            var v = labelSelect.value;
            if (v !== 'auto' && v !== 'all' && v !== 'none') v = 'auto';
            _layoutConfig.labelMode = v as SemanticLabelMode;
            saveSemanticLayoutConfig(_layoutConfig);
            computeAutoLabels(_renderNodes, _layoutConfig.labelMode);
            _applyFocus();
        });
    }
    var fitBtn = document.getElementById('semantic-graph-fit-btn');
    if (fitBtn) fitBtn.addEventListener('click', function() { _fitView(true); });
    var searchEl = document.getElementById('semantic-graph-search') as HTMLInputElement | null;
    if (searchEl) {
        var searchInput = searchEl;
        searchInput.addEventListener('keydown', function(ev: KeyboardEvent) {
            if (ev.key === 'Escape') {
                searchInput.value = '';
                searchInput.blur();
                return;
            }
            if (ev.key !== 'Enter') return;
            var raw = searchInput.value.trim();
            var q = raw.toLowerCase();
            if (!q) return;
            var found: any = null;
            for (var si = 0; si < _renderNodes.length; si++) {
                if (String(_renderNodes[si].name || '').toLowerCase().indexOf(q) >= 0) {
                    found = _renderNodes[si];
                    break;
                }
            }
            if (!found) {
                if (window.ToastModule && window.ToastModule.error) {
                    window.ToastModule.error(t('graph.semantic.searchNoResult', { query: raw }));
                }
                return;
            }
            if (_pathMode) _setPathMode(false);
            _selectedNode = found;
            _applyFocus();
            if (found.kind === 'entity' || found.kind === 'concept') _showNeighbors(found);
            _zoomToNode(found);
            searchInput.blur();
        });
    }
    var scopeEl = document.getElementById('semantic-graph-scope');
    if (scopeEl) scopeEl.addEventListener('change', function() { refresh(); });
    var docsEl = document.getElementById('semantic-graph-docs');
    if (docsEl) docsEl.addEventListener('change', function() { refresh(); });
    var limitEl = document.getElementById('semantic-graph-limit');
    if (limitEl) limitEl.addEventListener('change', function() { refresh(); });
    document.addEventListener('click', function(ev: MouseEvent) {
        if (!_isInsideEl(ev.target, '.semantic-scope-wrap')) {
            var pop = document.getElementById('semantic-scope-popover');
            if (pop) pop.hidden = true;
        }
        if (!_isInsideEl(ev.target, '.semantic-export-wrap') || _isInsideEl(ev.target, '.semantic-export-item')) {
            var menu = document.getElementById('semantic-export-menu');
            if (menu) menu.hidden = true;
        }
    });
}

function _createNodeShape(sel: SemanticGraphSelection, d: SemanticGraphNode) {
    var r = _nodeRadius(d);
    sel.append('circle')
        .attr('class', 'node-hit')
        .attr('r', r + 7)
        .attr('fill', 'transparent');
    sel.append('circle')
        .attr('class', 'node-halo')
        .attr('r', r + 2.6);
    if (d.kind === 'concept') {
        var s = r * 0.8;
        sel.append('rect')
            .attr('class', 'node-shape')
            .attr('x', -s).attr('y', -s)
            .attr('width', s * 2).attr('height', s * 2)
            .attr('rx', 1.5)
            .attr('transform', 'rotate(45)')
            .attr('fill', _nodeColor(d));
    } else if (d.kind === 'doc') {
        var ds = Math.max(2.4, r);
        sel.append('rect')
            .attr('class', 'node-shape node-shape-doc')
            .attr('x', -ds).attr('y', -ds)
            .attr('width', ds * 2).attr('height', ds * 2)
            .attr('rx', 1.8)
            .attr('fill', 'var(--surface)')
            .attr('stroke', _nodeColor(d))
            .attr('stroke-width', 1.35);
    } else {
        sel.append('circle')
            .attr('class', 'node-shape')
            .attr('r', r)
            .attr('fill', _nodeColor(d))
            .attr('stroke', _nodeColor(d))
            .attr('stroke-width', 0.6);
    }
    sel.append('circle')
        .attr('class', 'node-ring')
        .attr('r', r + 4.5)
        .attr('stroke', _nodeColor(d))
        .attr('stroke-width', 1.6)
        .style('opacity', 0);
    sel.append('text')
        .attr('class', 'node-label')
        .attr('dy', r + 10.5)
        .attr('text-anchor', 'middle')
        .attr('font-size', _nodeFontSize(d))
        .attr('font-weight', d.kind === 'doc' ? '400' : (semanticIsHubLabel(d) ? '600' : '450'))
        .attr('fill', _nodeLabelFill(d))
        .style('pointer-events', 'none')
        .text(_displayName(d));
}

function _bindEdgeInteraction(selection: SemanticGraphSelection) {
    selection
        .on('mouseenter', function(evt: MouseEvent, d: SemanticGraphEdge) {
            if (_hoverNode) return;
            _showEdgeTooltip(d, evt);
        })
        .on('mousemove', function(evt: MouseEvent) { _positionTooltip(evt); })
        .on('mouseleave', function() {
            if (!_hoverNode) _hideTooltip();
        })
        .on('click', function(evt: MouseEvent, d: SemanticGraphEdge) {
            evt.stopPropagation();
            if (d.pending) _showPendingForEdge(d);
        });
}

function _render(data: SemanticGraphData | null) {
    var body = _graphBody();
    var container = _container();
    if (!container || !body) return;
    container.style.display = 'block';
    // 清理 G3 渲染的 svg 与上一次渲染的空态占位
    _clearSvg();
    body.querySelectorAll('svg').forEach(function(s) { s.remove(); });
    container.innerHTML = '';

    var visible = _visibleGraph(data);
    if (!visible.nodes.length) {
        _showEmpty();
        return;
    }

    var width = container.clientWidth || body.clientWidth || 800;
    var height = container.clientHeight || body.clientHeight || 560;
    _renderWidth = width;
    _renderHeight = height;
    setSemanticNodeScale(_layoutConfig.nodeScale);

    var svgEl: SemanticGraphSelection = window.d3.select(container)
        .append('svg')
        .attr('id', 'semantic-graph-svg')
        .attr('width', width)
        .attr('height', height)
        .style('display', 'block')
        .style('width', '100%')
        .style('height', '100%');
    _svg = svgEl;

    _zoom = window.d3.zoom()
        .scaleExtent([0.2, 6])
        .on('zoom', function(evt: { transform: { k: number } }) {
            _currentZoomK = evt.transform.k;
            if (_rootG) _rootG.attr('transform', evt.transform);
            var pct = document.getElementById('semantic-graph-zoom-percent');
            if (pct) pct.textContent = Math.round(evt.transform.k * 100) + '%';
        });
    svgEl.call(_zoom);
    svgEl.on('dblclick.zoom', null);

    var defs = svgEl.append('defs');
    _DIMENSION_ORDER.forEach(function(dim: string, idx: number) {
        defs.append('marker')
            .attr('id', 'semantic-arrow-dim-' + idx)
            .attr('viewBox', '0 -4 9 8')
            .attr('refX', 8).attr('refY', 0)
            .attr('markerWidth', 7).attr('markerHeight', 7)
            .attr('markerUnits', 'userSpaceOnUse')
            .attr('orient', 'auto')
            .append('path')
            .attr('d', 'M0,-3.2 L8,0 L0,3.2 Z')
            .attr('fill', _dimensionColor(dim));
    });
    defs.append('marker')
        .attr('id', 'semantic-arrow-path')
        .attr('viewBox', '0 -4 9 8')
        .attr('refX', 8).attr('refY', 0)
        .attr('markerWidth', 7).attr('markerHeight', 7)
        .attr('markerUnits', 'userSpaceOnUse')
        .attr('orient', 'auto')
        .append('path')
        .attr('d', 'M0,-3.2 L8,0 L0,3.2 Z')
        .attr('fill', _PATH_COLOR);

    _rootG = svgEl.append('g').attr('class', 'semantic-graph-root');
    _hullsG = _rootG.append('g').attr('class', 'semantic-cluster-hulls');
    _edgesG = _rootG.append('g').attr('class', 'semantic-graph-edges');
    _edgeHitG = _rootG.append('g').attr('class', 'semantic-graph-edge-hits');
    _nodesG = _rootG.append('g').attr('class', 'semantic-graph-nodes');

    var links: SemanticGraphEdge[] = visible.links.map(function(e: SemanticGraphEdge) {
        return {
            source: e.source,
            target: e.target,
            weight: e.weight || 1,
            relation_type: e.relation_type,
            pending: !!e.pending,
            pending_ids: e.pending_ids || []
        };
    });
    var nodes: SemanticGraphNode[] = visible.nodes.map(function(n: SemanticGraphNode) {
        return Object.assign({}, n, { weight: n.count || 1 });
    });
    var idIndex: Record<string, SemanticGraphNode> = {};
    nodes.forEach(function(n: SemanticGraphNode) { idIndex[n.id] = n; });
    links = links.filter(function(l: SemanticGraphEdge) {
        return idIndex[endId(l.source)] && idIndex[endId(l.target)];
    });
    _renderNodes = nodes;
    _renderLinks = links;

    var layoutResult = buildSemanticSimulation(nodes, links, width, height, {
        layout: _state.layout,
        density: _layoutConfig.density,
        d3: window.d3
    });
    var simulation: any = layoutResult.simulation;
    _simulation = simulation;

    // 聚类 / 类别分组底纹与分组标签
    if ((_state.layout === 'cluster' || _state.layout === 'category') && _hullsG) {
        var hullsGroup = _hullsG;
        Object.keys(layoutResult.groups).forEach(function(key: string, idx: number) {
            var color = _dimensionColor(_DIMENSION_ORDER[idx % _DIMENSION_ORDER.length]);
            var rect = hullsGroup.append('rect')
                .attr('class', 'semantic-cluster-hull')
                .attr('rx', 14).attr('ry', 14)
                .attr('stroke', color).attr('fill', color);
            var label = hullsGroup.append('text')
                .attr('class', 'semantic-cluster-label')
                .text(_groupDisplayName(key, _state.layout));
            _hullItems.push({
                key: key,
                nodes: layoutResult.groups[key],
                bbox: null,
                rect: rect,
                label: label
            });
        });
    }

    var linkEls = _edgesG.selectAll('path.edge').data(links).enter().append('path')
        .attr('class', function(d: SemanticGraphEdge) { return 'edge' + (d.pending ? ' is-pending' : ''); })
        .attr('fill', 'none')
        .attr('stroke', function(d: SemanticGraphEdge) { return _edgeColor(d); })
        .attr('stroke-width', function(d: SemanticGraphEdge) { return _edgeWidth(d); })
        .attr('stroke-dasharray', function(d: SemanticGraphEdge) { return _edgeDash(d); })
        .attr('stroke-linecap', 'round')
        .style('opacity', function(d: SemanticGraphEdge) { return _edgeOpacity(d); });

    var edgeHitEls = _edgeHitG.selectAll('path.edge-hit').data(links).enter().append('path')
        .attr('class', 'edge-hit')
        .attr('fill', 'none');
    _bindEdgeInteraction(edgeHitEls);

    var nodeEls = _nodesG.selectAll('g').data(nodes).enter().append('g')
        .attr('class', function(d: SemanticGraphNode) { return 'semantic-graph-node semantic-graph-node-' + (d.kind || 'object'); })
        .style('cursor', 'pointer');
    nodeEls.each(function(this: unknown, d: SemanticGraphNode) {
        _createNodeShape(window.d3.select(this), d);
    });

    nodeEls.on('mouseenter', function(evt: MouseEvent, d: SemanticGraphNode) {
        _hoverNode = d;
        _applyFocus();
        _showNodeTooltip(d, evt);
    }).on('mousemove', function(evt: MouseEvent) {
        _positionTooltip(evt);
    }).on('mouseleave', function(_evt: MouseEvent, d: SemanticGraphNode) {
        if (_hoverNode !== d) return;
        _hoverNode = null;
        _hideTooltip();
        _applyFocus();
    }).on('click', function(evt: MouseEvent, d: SemanticGraphNode) {
        evt.stopPropagation();
        _onNodeClick(d);
    }).on('dblclick', function(evt: MouseEvent, d: SemanticGraphNode) {
        evt.stopPropagation();
        _expandAround(d);
    });

    _linkEls = linkEls;
    _edgeHitEls = edgeHitEls;
    _nodeEls = nodeEls;
    _pathStart = null;

    _updatePositions();
    simulation.on('tick', _updatePositions);
    _attachSemanticDrag(nodeEls, simulation);
    computeAutoLabels(nodes, _layoutConfig.labelMode);
    _applyFocus();
    _fitView(false);

    // 点击空白：取消焦点与详情；路径模式下回到选起点提示
    svgEl.on('click', function() {
        _hoverNode = null;
        _hideTooltip();
        if (_pathMode) {
            _pathHighlight = null;
            _pathStart = null;
            _pathHint(t('graph.semantic.pathStart'));
        }
        _selectedNode = null;
        var panel = _neighborPanel();
        if (panel) panel.style.display = 'none';
        _applyFocus();
    });
    svgEl.on('dblclick', function() { _fitView(true); });
}

function _highlight(activeNode: SemanticGraphNode | null) {
    if (activeNode) _selectedNode = activeNode;
    _applyFocus();
}

function _escHtml(s: any): string {
    return String(s == null ? '' : s)
        .replace(/&/g, '&amp;')
        .replace(/</g, '&lt;')
        .replace(/>/g, '&gt;')
        .replace(/"/g, '&quot;')
        .replace(/'/g, '&#39;');
}

function _nodeKindLabel(kind?: string) {
    if (kind === 'concept') return t('graph.semantic.concept');
    if (kind === 'doc') return t('graph.semantic.doc');
    return t('graph.semantic.entity');
}

function _typeDimension(code?: string) {
    var item = code ? _typeMap[code] : null;
    return (item && item.dimension) || _FALLBACK_DIMENSION;
}

function _dimensionLabel(dim: string) {
    var key = _DIMENSION_I18N[dim];
    return key ? t(key) : dim;
}

function _localBreakdown(d: SemanticGraphNode): Array<{ code: string; weight: number }> {
    var counts: Record<string, number> = {};
    _renderLinks.forEach(function(e: SemanticGraphEdge) {
        if (endId(e.source) !== d.id && endId(e.target) !== d.id) return;
        counts[e.relation_type] = (counts[e.relation_type] || 0) + (e.weight || 1);
    });
    return Object.keys(counts).map(function(code) {
        return { code: code, weight: counts[code] };
    }).sort(function(a, b) { return b.weight - a.weight; });
}

function _shapeSwatchHtml(d: SemanticGraphNode, size: number) {
    var color = _nodeColor(d);
    if (d.kind === 'concept') {
        return '<span class="semantic-tt-diamond" style="width:' + Math.round(size * 0.78) + 'px;height:' + Math.round(size * 0.78) +
            'px;background:' + color + '"></span>';
    }
    if (d.kind === 'doc') {
        return '<span class="semantic-tt-doc" style="width:' + size + 'px;height:' + size + 'px;border-color:' + color + '"></span>';
    }
    return '<span class="semantic-tt-dot" style="width:' + size + 'px;height:' + size + 'px;background:' + color + '"></span>';
}

function _graphTooltip(): HTMLElement | null {
    var body = _graphBody();
    if (!body) return null;
    var el = document.getElementById('semantic-graph-tooltip');
    if (!el) {
        el = document.createElement('div');
        el.id = 'semantic-graph-tooltip';
        el.className = 'semantic-graph-tooltip';
        el.style.display = 'none';
        body.appendChild(el);
    }
    return el;
}

function _positionTooltip(evt: MouseEvent) {
    var body = _graphBody();
    var el = _graphTooltip();
    if (!body || !el || el.style.display === 'none') return;
    var rect = body.getBoundingClientRect();
    var tw = el.offsetWidth || 252;
    var th = el.offsetHeight || 100;
    var x = evt.clientX - rect.left + 16;
    var y = evt.clientY - rect.top + 16;
    if (x + tw > rect.width - 10) x = evt.clientX - rect.left - tw - 14;
    if (y + th > rect.height - 10) y = evt.clientY - rect.top - th - 14;
    x = Math.max(8, Math.min(Math.max(8, rect.width - tw - 8), x));
    y = Math.max(8, Math.min(Math.max(8, rect.height - th - 8), y));
    el.style.left = Math.round(x) + 'px';
    el.style.top = Math.round(y) + 'px';
}

function _hideTooltip() {
    var el = document.getElementById('semantic-graph-tooltip');
    if (el) el.style.display = 'none';
}

function _showNodeTooltip(d: SemanticGraphNode, evt: MouseEvent) {
    var el = _graphTooltip();
    if (!el) return;
    var breakdown = _localBreakdown(d).slice(0, 4);
    var kind = _nodeKindLabel(d.kind);
    if (d.kind === 'entity' && d.entity_type) {
        kind += ' · ' + t('graph.semantic.entityType') + ': ' + d.entity_type;
    }
    var html = '<div class="semantic-tt-head">' + _shapeSwatchHtml(d, 9) +
        '<span class="semantic-tt-name">' + _escHtml(d.name || d.id) + '</span>' +
        '<span class="semantic-tt-kind">' + _escHtml(kind) + '</span></div>';
    html += '<div class="semantic-tt-meta">';
    html += '<span>' + _escHtml(t('graph.semantic.mentionCount', { count: Number(d.count) || 0 })) + '</span>';
    if (typeof d.confidence === 'number' && d.confidence > 0) {
        html += '<span>' + _escHtml(t('graph.semantic.confidence')) + ' ' + Math.round(d.confidence * 100) + '%</span>';
    }
    if (d._deg) {
        html += '<span>' + _escHtml(t('graph.semantic.degreeCount', { count: d._deg })) + '</span>';
    }
    html += '</div>';
    if (d.description) {
        var desc = String(d.description);
        html += '<div class="semantic-tt-desc">' + _escHtml(desc.length > 140 ? desc.slice(0, 139) + '…' : desc) + '</div>';
    }
    if (breakdown.length) {
        html += '<div class="semantic-tt-breakdown">';
        breakdown.forEach(function(item) {
            var color = _dimensionColor(_typeDimension(item.code));
            html += '<div class="semantic-tt-bd-row"><span class="semantic-tt-bd-swatch" style="background:' + color + '"></span>' +
                '<span class="semantic-tt-bd-label">' + _escHtml(_typeLabel(_typeMap[item.code] || { code: item.code })) + '</span>' +
                '<span class="semantic-tt-bd-val">×' + item.weight + '</span></div>';
        });
        html += '</div>';
    }
    el.innerHTML = html;
    el.style.display = 'block';
    _positionTooltip(evt);
}

function _showEdgeTooltip(link: SemanticGraphEdge, evt: MouseEvent) {
    var el = _graphTooltip();
    if (!el) return;
    var rt = _typeMap[link.relation_type] || {
        code: link.relation_type,
        label: link.relation_type,
        dimension: _FALLBACK_DIMENSION,
        directed: true
    };
    var dim = rt.dimension || _FALLBACK_DIMENSION;
    var src = typeof link.source === 'object' ? link.source : null;
    var tgt = typeof link.target === 'object' ? link.target : null;
    var srcName = src ? (src.name || src.id) : endId(link.source);
    var tgtName = tgt ? (tgt.name || tgt.id) : endId(link.target);
    var arrow = rt.directed === false ? '↔' : '→';
    var color = _dimensionColor(dim);
    var html = '<div class="semantic-tt-edge-title"><span class="semantic-tt-bd-swatch" style="background:' + color + '"></span>' +
        _escHtml(_typeLabel(rt)) + '<span class="semantic-tt-kind">' + _escHtml(_dimensionLabel(dim)) + '</span></div>' +
        '<div class="semantic-tt-edge-route">' + _escHtml(srcName) +
        '<span class="semantic-tt-edge-arrow">' + arrow + '</span>' + _escHtml(tgtName) + '</div>' +
        '<div class="semantic-tt-note">' + _escHtml(t('graph.semantic.weightNote', { weight: Number(link.weight) || 1 })) +
        (link.pending ? ' · ' + _escHtml(t('graph.semantic.pendingBadge')) : '') + '</div>';
    el.innerHTML = html;
    el.style.display = 'block';
    _positionTooltip(evt);
}

function _neighborIdSet(id: string) {
    var set = new Set<string>();
    set.add(id);
    _renderLinks.forEach(function(l: SemanticGraphEdge) {
        var s = endId(l.source), tt = endId(l.target);
        if (s === id) set.add(tt);
        if (tt === id) set.add(s);
    });
    return set;
}

function _dimIndex(edge: SemanticGraphEdge) {
    var item = _typeMap[edge.relation_type];
    var dim = item && item.dimension ? item.dimension : _FALLBACK_DIMENSION;
    var idx = _DIMENSION_ORDER.indexOf(dim);
    return idx >= 0 ? idx : _DIMENSION_ORDER.indexOf(_FALLBACK_DIMENSION);
}

/** 关系类型是否为有向关系（SAME_AS / COMPARES_WITH / CONTRADICTS 等对称关系不显示箭头） */
function _isDirectedEdge(edge: SemanticGraphEdge) {
    var item = edge ? _typeMap[edge.relation_type] : null;
    return !item || item.directed !== false;
}

function _applyFocus() {
    if (!_svg || !_nodeEls || !_linkEls) return;
    var path = _pathHighlight;
    var focusId = _hoverNode ? _hoverNode.id : (_selectedNode ? _selectedNode.id : '');
    var focusSet: Set<string> | null = null;
    var focusLabels: Set<string> | null = null;
    if (!path && focusId) {
        focusSet = _neighborIdSet(focusId);
        focusLabels = computeFocusLabelSet(_renderNodes, focusSet, focusId);
    }

    _nodeEls.style('opacity', function(d: SemanticGraphNode) {
        if (path) return path.nodeIds[d.id] ? 1 : 0.14;
        if (focusSet) return focusSet.has(d.id) ? 1 : 0.13;
        return 1;
    });
    _nodeEls.select('.node-ring')
        .style('opacity', function(d: SemanticGraphNode) {
            if (path) return path.nodeIds[d.id] ? '1' : '0';
            return focusId && d.id === focusId ? '1' : '0';
        })
        .attr('stroke', function(d: SemanticGraphNode) {
            if (path && path.nodeIds[d.id]) return _PATH_COLOR;
            return _nodeColor(d);
        })
        .attr('stroke-width', function(d: SemanticGraphNode) {
            return path && path.nodeIds[d.id] ? 2 : 1.6;
        });
    _nodeEls.select('text.node-label').style('display', function(d: SemanticGraphNode) {
        if (path) return path.nodeIds[d.id] ? '' : 'none';
        if (focusLabels) return focusLabels.has(d.id) ? '' : 'none';
        return (_layoutConfig.labelMode !== 'none' && d._autoLabel) ? '' : 'none';
    });

    _linkEls.each(function(this: unknown, d: SemanticGraphEdge) {
        var el = window.d3.select(this);
        var s = endId(d.source), t = endId(d.target);
        var stroke = _edgeColor(d);
        var width = _edgeWidth(d);
        var dash = _edgeDash(d);
        var opacity: number = _edgeOpacity(d);
        var marker: string | null = null;
        var directed = _isDirectedEdge(d);
        var dimMarker = 'url(#semantic-arrow-dim-' + _dimIndex(d) + ')';
        d._arrow = false;
        if (path) {
            var onPath = _edgeOnPath(d, path.hops);
            if (onPath) {
                stroke = _PATH_COLOR;
                width = 2.1;
                dash = null;
                opacity = 1;
                marker = directed ? 'url(#semantic-arrow-path)' : null;
                d._arrow = directed;
            } else {
                opacity = 0.07;
            }
        } else if (focusId) {
            var connected = (s === focusId || t === focusId);
            if (connected) {
                opacity = d.pending ? 0.72 : 0.92;
                width = Math.max(width + 0.35, 1.25);
                marker = directed ? dimMarker : null;
                d._arrow = directed;
            } else {
                opacity = 0.055;
            }
        } else if (directed) {
            // 默认视图：有向关系直接显示箭头；对称关系保持无箭头
            marker = dimMarker;
            d._arrow = true;
        }
        el.style('opacity', opacity)
            .attr('stroke', stroke)
            .attr('stroke-width', width)
            .attr('stroke-dasharray', dash)
            .attr('marker-end', marker)
            .attr('d', semanticEdgePath(d));
    });
    if (_edgeHitEls) _edgeHitEls.attr('d', semanticEdgePath);
}

function _updateHulls() {
    if (!_hullItems.length || !_hullsG) return;
    _hullItems.forEach(function(item) {
        var x1 = Infinity, y1 = Infinity, x2 = -Infinity, y2 = -Infinity;
        item.nodes.forEach(function(n: SemanticGraphNode) {
            var r = _nodeRadius(n) + 4;
            x1 = Math.min(x1, (n.x || 0) - r);
            y1 = Math.min(y1, (n.y || 0) - r);
            x2 = Math.max(x2, (n.x || 0) + r);
            y2 = Math.max(y2, (n.y || 0) + r);
        });
        if (!Number.isFinite(x1)) return;
        item.bbox = { x1: x1, y1: y1, x2: x2, y2: y2 };
        item.rect
            .attr('x', x1 - 12).attr('y', y1 - 27)
            .attr('width', (x2 - x1) + 24).attr('height', (y2 - y1) + 39);
        item.label.attr('x', x1 - 12).attr('y', y1 - 35);
    });
}

function _groupDisplayName(key: string, layout: SemanticLayoutMode) {
    if (layout === 'category') {
        if (key === 'doc') return t('graph.semantic.doc');
        if (key === 'concept') return t('graph.semantic.concept');
        if (key.indexOf('entity:') === 0) return t('graph.semantic.entity') + ' · ' + key.slice(7);
    }
    return key;
}

function _pathHint(text?: string) {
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

function _edgeOnPath(edge: SemanticGraphEdge, hops: SemanticGraphPathHop[]) {
    var s = typeof edge.source === 'object' && edge.source ? edge.source.object_id : undefined;
    var t = typeof edge.target === 'object' && edge.target ? edge.target.object_id : undefined;
    return hops.some(function(h: SemanticGraphPathHop) {
        return (s === h.source && t === h.target) || (s === h.target && t === h.source);
    });
}

function _clearPathHighlight() {
    _pathHighlight = null;
    _applyFocus();
}

function _highlightPath(nodes: SemanticGraphNode[], hops: SemanticGraphPathHop[]) {
    var ids: Record<string, boolean> = {};
    var byObject: Record<string, string> = {};
    (_renderNodes || []).forEach(function(n: SemanticGraphNode) {
        if (n.object_id) byObject[n.object_id] = n.id;
    });
    nodes.forEach(function(n: SemanticGraphNode) { ids[byObject[n.id] || n.id] = true; });
    _pathHighlight = { nodeIds: ids, hops: hops || [] };
    _applyFocus();
}

function _pickPathNode(d: SemanticGraphNode) {
    if (!_pathStart) {
        _pathStart = d;
        _pathHighlight = null;
        _selectedNode = d;
        _applyFocus();
        _pathHint(t('graph.semantic.pathEnd'));
        return;
    }
    if (d.id === _pathStart.id) return;
    _requestPath(_pathStart, d);
}

function _requestPath(start: SemanticGraphNode, end: SemanticGraphNode) {
    if (!window.api || !window.api.getSemanticPath || !start.object_id || !end.object_id) return;
    _pathHint(t('graph.semantic.pathLoading'));
    window.api.getSemanticPath({ source_id: start.object_id, target_id: end.object_id, max_depth: 5 })
        .then(function(result: SemanticGraphPathResult) {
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
        .catch(function(err: Error) {
            _pathHint('加载失败: ' + (err && err.message ? err.message : String(err)));
        });
}

function _setPathMode(active: boolean) {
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

function _onNodeClick(d: SemanticGraphNode) {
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

function _updateStats(data: SemanticGraphData | null) {
    var notesEl = document.getElementById('graph-stat-notes');
    var topicsEl = document.getElementById('graph-stat-topics');
    if (!notesEl || !topicsEl) return;
    var visible = _visibleGraph(data);
    notesEl.textContent = String(visible.nodes.length);
    topicsEl.textContent = String(visible.links.length);

    document.querySelectorAll('.graph-stats-bar [data-i18n]').forEach(function(el) { (el as HTMLElement).style.display = 'none'; });
    notesEl.title = t('graph.semantic.objectSuffix');
    topicsEl.title = t('graph.semantic.edgeSuffix');

    var pendingCount = visible.links.filter(function(l: SemanticGraphEdge) { return !!l.pending; }).length;
    var pendingBadge = document.getElementById('semantic-graph-pending-badge');
    if (pendingBadge) {
        pendingBadge.textContent = pendingCount ? String(pendingCount) : '';
        pendingBadge.style.display = pendingCount ? '' : 'none';
    }
    var hiddenCount = Object.keys(_state.hiddenTypes).filter(function(k) { return _state.hiddenTypes[k]; }).length;
    var relBadge = document.getElementById('semantic-graph-relation-badge');
    if (relBadge) {
        relBadge.textContent = hiddenCount ? String(hiddenCount) : '';
        relBadge.style.display = hiddenCount ? '' : 'none';
    }
}

function _renderLegend(data: SemanticGraphData | null) {
    var legend = document.getElementById('graph-legend');
    if (!legend) return;
    var visible = _visibleGraph(data);
    var hasEntities = visible.nodes.some(function(n: SemanticGraphNode) { return n.kind === 'entity'; });
    var hasConcepts = visible.nodes.some(function(n: SemanticGraphNode) { return n.kind === 'concept'; });
    var hasDocs = visible.nodes.some(function(n: SemanticGraphNode) { return n.kind === 'doc'; });
    var html = '';
    if (hasEntities) {
        html += '<span class="graph-legend-item"><span class="semantic-legend-icon is-entity" style="background:' +
            _cssVar('--graph-node-entity-product', '#7A9CC6') + '"></span>' + _escHtml(t('graph.semantic.entity')) + '</span>';
    }
    if (hasConcepts) {
        html += '<span class="graph-legend-item"><span class="semantic-legend-icon is-concept" style="background:' +
            _cssVar('--graph-node-concept', '#B29AF7') + '"></span>' + _escHtml(t('graph.semantic.concept')) + '</span>';
    }
    if (hasDocs) {
        html += '<span class="graph-legend-item"><span class="semantic-legend-icon is-doc" style="border-color:' +
            _cssVar('--graph-node-doc', '#909CB0') + '"></span>' + _escHtml(t('graph.semantic.doc')) + '</span>';
    }
    // 边图例按维度聚合：只展示当前可见边里出现的维度。
    var dims: Record<string, number> = {};
    visible.links.forEach(function(e: SemanticGraphEdge) {
        var item = _typeMap[e.relation_type];
        var dim = item ? item.dimension : _FALLBACK_DIMENSION;
        if (!dim) return;
        dims[dim] = (dims[dim] || 0) + 1;
    });
    var hasDims = Object.keys(dims).length > 0;
    if (hasDims && (hasEntities || hasConcepts || hasDocs)) {
        html += '<span class="graph-legend-sep" aria-hidden="true"></span>';
    }
    _DIMENSION_ORDER.forEach(function(dim: string) {
        if (!dims[dim]) return;
        var dash = _dimensionDash(dim);
        var dashAttr = dash ? ' stroke-dasharray="' + dash + '"' : '';
        html += '<span class="graph-legend-item">' +
            '<svg class="graph-legend-line-svg" width="16" height="5" viewBox="0 0 16 5" aria-hidden="true">' +
            '<line x1="0" y1="2.5" x2="16" y2="2.5" stroke="' + _dimensionColor(dim) +
            '" stroke-width="1.6" stroke-linecap="round"' + dashAttr + '></line></svg>' +
            _escHtml(_dimensionLabel(dim)) + '</span>';
    });
    legend.innerHTML = html;
    legend.classList.add('is-semantic-legend');
    legend.style.display = html ? '' : 'none';
}

// ---- 关系类型过滤面板（13 类，多选显隐）----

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
    types.forEach(function(item: SemanticRelationType) {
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
}

function _setTypeVisible(code: string, visible: boolean) {
    if (visible) delete _state.hiddenTypes[code];
    else _state.hiddenTypes[code] = true;
    _applyFilter();
}

function setAllTypes(visible: boolean) {
    _relationTypes().forEach(function(item: SemanticRelationType) {
        if (visible) delete _state.hiddenTypes[item.code];
        else _state.hiddenTypes[item.code] = true;
    });
    _applyFilter();
}

function toggleRelationFilter(force?: boolean) {
    var panel = document.getElementById('semantic-relation-filter');
    if (!panel) return;
    var open = typeof force === 'boolean' ? force : panel.style.display === 'none';
    if (open) _renderFilterPanel();
    panel.style.display = open ? 'block' : 'none';
    var btn = document.getElementById('semantic-graph-relation-btn');
    if (btn) btn.classList.toggle('active', open);
}

function _showEmpty(message?: string) {
    _clearSvg();
    var container = _container();
    if (!container) return;
    container.style.display = 'block';
    container.innerHTML = '<div class="graph-empty" style="display:block;">' + _escHtml(message || t('graph.semantic.empty')) + '</div>';
}

async function load() {
    await window.loadLazyScript('d3.min.js').catch(function() { return false; });
    await _loadRelationTypes();
    _bindNeighborPanel();
    _bindPendingPanel();
    _bindSemanticControls();
    _syncSemanticControls();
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
    window.api.getSemanticGraphData(req).then(function(result: SemanticGraphDataResult) {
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
    }).catch(function(err) {
        _state.loading = false;
        if (loading) loading.style.display = 'none';
        _showEmpty('加载失败: ' + (err && err.message ? err.message : String(err)));
    });
}

function zoomBy(factor: number) {
    if (!_svg || !_zoom) return;
    _svg.transition().duration(150).call(_zoom.scaleBy, factor);
}

function zoomReset() {
    _fitView(true);
}

function refresh() {
    var limitEl = document.getElementById('semantic-graph-limit') as HTMLInputElement | null;
    var scopeEl = document.getElementById('semantic-graph-scope') as HTMLSelectElement | null;
    var docsEl = document.getElementById('semantic-graph-docs') as HTMLInputElement | null;
    if (limitEl) _state.limit = parseInt(limitEl.value, 10) || 80;
    if (scopeEl) _state.scope = scopeEl.value || 'auto';
    if (docsEl) _state.includeDocs = !!docsEl.checked;
    load();
}

function setModeActive(active: boolean) {
    var container = _container();
    var controls = document.getElementById('graph-semantic-controls');
    if (container) container.style.display = active ? 'block' : 'none';
    if (controls) controls.style.display = active ? 'flex' : 'none';
    if (active) {
        _bindSemanticControls();
        _syncSemanticControls();
        _observeGraphResize();
        refresh();
    } else {
        _disconnectGraphResize();
        _setPathMode(false);
        toggleRelationFilter(false);
        togglePendingPanel(false);
        toggleScopeFilter(false);
        toggleExportMenu(false);
        _hideNeighbors();
        _clearSvg();
        var legend = document.getElementById('graph-legend');
        if (legend) legend.classList.remove('is-semantic-legend');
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
window.semanticGraphToggleScopeFilter = toggleScopeFilter;
window.semanticGraphToggleExportMenu = toggleExportMenu;

})();
