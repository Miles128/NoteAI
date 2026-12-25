// ============================================================================
// semantic-graph-renderer.ts —— 语义星云图 D3 绘制与视图模型（I2 K2 拆分）
// 职责：数据模型 interface、共享可变状态袋 _sg、主题常量、节点/边/凸包/标签/tooltip 绘制与邻居面板 DOM 渲染。
// 对外依赖：./semantic-graph-layout 纯几何函数；跨模块交互函数经 ES import 调用。
// ============================================================================
import { t } from './semantic-graph';
import { _applyFocus, _attachSemanticDrag, _bindEdgeInteraction, _expandAround, _fitView, _navigateNeighbor, _neighborPanel, _onNodeClick, _pathHint } from './semantic-graph-interactions';
import { _typeLabel, _visibleGraph } from './semantic-graph-toolbar';
import { SemanticLayoutConfig, SemanticLayoutMode, loadSemanticLayoutConfig, semanticNodeRadius, semanticEdgeWidth, semanticBaseEdgeOpacity, semanticEdgePath, buildSemanticSimulation, computeAutoLabels, setSemanticNodeScale, semanticShortName, semanticLabelFontSize, semanticIsHubLabel, endId } from './semantic-graph-layout';

export interface SemanticGraphTransition {
    duration(ms: number): SemanticGraphTransition;
    call(fn: unknown, ...args: unknown[]): SemanticGraphTransition;
}
export interface SemanticGraphSelection {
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
export interface SemanticGraphZoom {
    scaleExtent(values: [number, number]): SemanticGraphZoom;
    on(type: string, listener: ((...args: never[]) => unknown) | null): SemanticGraphZoom;
    scaleBy(...args: never[]): unknown;
    transform(...args: never[]): unknown;
}
export interface SemanticGraphForce {
    distance(value: number): SemanticGraphForce;
    strength(value: number): SemanticGraphForce;
}
export interface SemanticGraphSimulation {
    stop(): void;
    force(name: string): SemanticGraphForce | null | undefined;
    force(name: string, force: unknown): SemanticGraphSimulation;
}
export interface SemanticRelationType {
    code: string;
    label?: string;
    dimension?: string;
    pending?: boolean;
    directed?: boolean;
}
export interface SemanticDimensionStyle {
    color: string;
    dash: string | null;
}
export interface SemanticGraphNode {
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
export interface SemanticGraphEdge {
    source: string | SemanticGraphNode;
    target: string | SemanticGraphNode;
    relation_type: string;
    weight?: number;
    pending?: boolean;
    pending_ids?: string[];
    _curve?: number;
    _arrow?: boolean;
}
export interface SemanticGraphData {
    nodes?: SemanticGraphNode[];
    edges?: SemanticGraphEdge[];
}
export interface SemanticGraphDataResult extends SemanticGraphData {
    success?: boolean;
    message?: string;
}
export interface SemanticGraphLink extends SemanticGraphEdge {
    source: SemanticGraphNode;
    target: SemanticGraphNode;
}
export interface SemanticGraphPathHop {
    source?: string;
    target?: string;
}
export interface SemanticGraphPathResult {
    success?: boolean;
    message?: string;
    path?: {
        nodes?: SemanticGraphNode[];
        edges: SemanticGraphPathHop[];
        length: number;
    };
}
export interface SemanticGraphExportResult {
    success?: boolean;
    message?: string;
    path?: string;
}
export interface SemanticGraphRequest {
    scope: string;
    limit: number;
    include_docs: boolean;
    filter?: string;
    center_id?: string;
}
export interface SemanticRelationBreakdown {
    code: string;
    weight: number;
}
export interface SemanticRelationRef {
    relation_type: string;
    direction?: string;
    edge_status?: string;
    evidence_text?: string;
}
export interface SemanticNeighbor {
    id: string;
    name?: string;
    kind?: string;
    path?: string;
    relations?: SemanticRelationRef[];
}
export interface SemanticNeighborsRequest {
    object_id: string;
    include_pending: boolean;
    limit: number;
    relation_types?: string[];
}
export interface SemanticNeighborsResult {
    success?: boolean;
    message?: string;
    neighbors?: SemanticNeighbor[];
}
export interface SemanticPendingRelation {
    id: string;
    source: { name: string };
    target: { name: string };
    relation_type: string;
    confidence?: number;
    evidence_text?: string;
    doc_title?: string;
    doc_path?: string;
}
export interface SemanticMutationResult {
    success?: boolean;
    message?: string;
}

export const _PATH_COLOR = '#e85d3a';
export const _DIMENSION_ORDER = ['层级', '功能', '时序', '对比', '结构', '演化'];
export const _DIMENSION_DASH: Record<string, string | null> = {
    '层级': null,
    '功能': null,
    '时序': null,
    '对比': '5 3',
    '结构': '2 3',
    '演化': '7 3'
};
export const _DIMENSION_TOKEN: Record<string, string> = {
    '层级': '--graph-edge-hierarchy',
    '功能': '--graph-edge-function',
    '时序': '--graph-edge-sequence',
    '对比': '--graph-edge-contrast',
    '结构': '--graph-edge-structure',
    '演化': '--graph-edge-evolution'
};
export const _DIMENSION_FALLBACK: Record<string, string> = {
    '层级': '#7AA2D6',
    '功能': '#5FBF8B',
    '时序': '#E0A65A',
    '对比': '#D985A6',
    '结构': '#8D97A8',
    '演化': '#A68CE8'
};
export const _ENTITY_TOKEN: Record<string, string> = {
    product: '--graph-node-entity-product',
    artifact: '--graph-node-entity-artifact',
    model: '--graph-node-entity-model',
    organization: '--graph-node-entity-organization',
    person: '--graph-node-entity-person',
    protocol: '--graph-node-entity-protocol',
    other: '--graph-node-entity-other'
};
export const _DIMENSION_I18N: Record<string, string> = {
    '层级': 'graph.dimension.hierarchy',
    '功能': 'graph.dimension.function',
    '时序': 'graph.dimension.sequence',
    '对比': 'graph.dimension.contrast',
    '结构': 'graph.dimension.structure',
    '演化': 'graph.dimension.evolution'
};
export const _FALLBACK_DIMENSION = '结构';

export interface SemanticGraphSharedBag {
    _state: { scope: string; limit: number; includeDocs: boolean; loading: boolean; error: null; data: null; hiddenTypes: Record<string, boolean>; relationTypes: SemanticRelationType[] | null; centerId: string; layout: SemanticLayoutMode; };
    _layoutConfig: SemanticLayoutConfig;
    _renderNodes: SemanticGraphNode[];
    _renderLinks: SemanticGraphEdge[];
    _renderWidth: number;
    _renderHeight: number;
    _dragBehavior: any;
    _data: SemanticGraphData | null;
    _typeMap: Record<string, SemanticRelationType>;
    _selectedNode: SemanticGraphNode | null;
    _hoverNode: SemanticGraphNode | null;
    _pendingFocus: string | null;
    _svg: SemanticGraphSelection | null;
    _simulation: SemanticGraphSimulation | null;
    _zoom: SemanticGraphZoom | null;
    _rootG: SemanticGraphSelection | null;
    _hullsG: SemanticGraphSelection | null;
    _nodesG: SemanticGraphSelection | null;
    _edgesG: SemanticGraphSelection | null;
    _edgeHitG: SemanticGraphSelection | null;
    _linkEls: SemanticGraphSelection | null;
    _edgeHitEls: SemanticGraphSelection | null;
    _nodeEls: SemanticGraphSelection | null;
    _hullItems: Array<{
    key: string;
    nodes: SemanticGraphNode[];
    bbox: { x1: number; y1: number; x2: number; y2: number } | null;
    rect: SemanticGraphSelection;
    label: SemanticGraphSelection;
}>;
    _pathMode: boolean;
    _pathStart: SemanticGraphNode | null;
    _pathHighlight: { nodeIds: Record<string, boolean>; hops: SemanticGraphPathHop[] } | null;
    _tooltipTimer: number | null;
    _currentZoomK: number;
    _resizeObserver: ResizeObserver | null;
    _resizeTimer: number | null;
    _pendingFocusIds: string[];
    _densityTimer: number | null;
    _nodeSizeTimer: number | null;
}

export const _sg: SemanticGraphSharedBag = {
    _state: {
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
},
    _layoutConfig: loadSemanticLayoutConfig(),
    _renderNodes: [],
    _renderLinks: [],
    _renderWidth: 800,
    _renderHeight: 560,
    _dragBehavior: null,
    _data: null,
    _typeMap: {},
    _selectedNode: null,
    _hoverNode: null,
    _pendingFocus: null,
    _svg: null,
    _simulation: null,
    _zoom: null,
    _rootG: null,
    _hullsG: null,
    _nodesG: null,
    _edgesG: null,
    _edgeHitG: null,
    _linkEls: null,
    _edgeHitEls: null,
    _nodeEls: null,
    _hullItems: [],
    _pathMode: false,
    _pathStart: null,
    _pathHighlight: null,
    _tooltipTimer: null,
    _currentZoomK: 1,
    _resizeObserver: null,
    _resizeTimer: null,
    _pendingFocusIds: [],
    _densityTimer: null,
    _nodeSizeTimer: null,
};

export function _cssVar(token: string, fallback: string) {
    return 'var(' + token + ', ' + fallback + ')';
}

export function _container() {
    return document.getElementById('semantic-graph-container');
}

export function _graphBody() {
    return document.getElementById('graph-panel-body');
}

export function _nodeColor(d: SemanticGraphNode) {
    if (d.kind === 'concept') return _cssVar('--graph-node-concept', '#B29AF7');
    if (d.kind === 'doc') return _cssVar('--graph-node-doc', '#909CB0');
    var key = d.entity_type && _ENTITY_TOKEN[d.entity_type] ? d.entity_type : 'other';
    return _cssVar(_ENTITY_TOKEN[key], '#7A9CC6');
}

export function _nodeLabelFill(d: SemanticGraphNode) {
    if (d.kind === 'doc') return _cssVar('--graph-node-label-doc', '#8b8f94');
    if (semanticIsHubLabel(d)) return _cssVar('--graph-node-label-hub', '#eef0f3');
    return _cssVar('--graph-node-label', '#c6ccd5');
}

export function _dimensionColor(dimension?: string) {
    var dim = dimension && _DIMENSION_TOKEN[dimension] ? dimension : _FALLBACK_DIMENSION;
    return _cssVar(_DIMENSION_TOKEN[dim], _DIMENSION_FALLBACK[dim]);
}

export function _dimensionDash(dimension?: string) {
    if (!dimension) return null;
    return _DIMENSION_DASH[dimension] !== undefined ? _DIMENSION_DASH[dimension] : null;
}

export function _edgeColor(edge: SemanticGraphEdge | null | undefined) {
    var item = edge ? _sg._typeMap[edge.relation_type] : null;
    return _dimensionColor(item ? item.dimension : _FALLBACK_DIMENSION);
}

export function _edgeDash(edge: SemanticGraphEdge | null | undefined) {
    if (!edge) return null;
    if (edge.pending) return '4 3';
    var item = _sg._typeMap[edge.relation_type];
    return _dimensionDash(item ? item.dimension : _FALLBACK_DIMENSION);
}

export function _nodeRadius(d: SemanticGraphNode) {
    return semanticNodeRadius(d);
}

export function _edgeWidth(d: SemanticGraphEdge) {
    return semanticEdgeWidth(d.weight);
}

export function _edgeOpacity(d: SemanticGraphEdge) {
    return semanticBaseEdgeOpacity(d);
}

export function _nodeFontSize(d: SemanticGraphNode) {
    return semanticLabelFontSize(d) + 'px';
}

export function _displayName(d: SemanticGraphNode) {
    return semanticShortName(d.name || d.id, 11);
}

export function _nodeRelationBreakdown(d: SemanticGraphNode): SemanticRelationBreakdown[] {
    if (!_sg._data || !d || !d.id) return [];
    var counts: Record<string, number> = {};
    (_sg._data.edges || []).forEach(function(e: SemanticGraphEdge) {
        if (_sg._state.hiddenTypes[e.relation_type]) return;
        if (e.source !== d.id && e.target !== d.id) return;
        counts[e.relation_type] = (counts[e.relation_type] || 0) + (e.weight || 1);
    });
    return Object.keys(counts)
        .map(function(code) { return { code: code, weight: counts[code] }; })
        .sort(function(a, b) { return b.weight - a.weight; })
        .slice(0, 6);
}

export function _nodeTooltip(d: SemanticGraphNode) {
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
            lines.push('· ' + _typeLabel(_sg._typeMap[item.code] || { code: item.code }) + ' ×' + item.weight);
        });
    }
    if (d.description) lines.push(d.description.length > 120 ? d.description.slice(0, 119) + '…' : d.description);
    return lines.join('\n');
}

export function _directionArrow(relations: SemanticRelationRef[]) {
    var hasOut = relations.some(function(r: SemanticRelationRef) { return r.direction === 'out'; });
    var hasIn = relations.some(function(r: SemanticRelationRef) { return r.direction === 'in'; });
    if (hasOut && hasIn) return '↔';
    return hasIn ? '←' : '→';
}

export function _renderNeighbors(listEl: HTMLElement, neighbors: SemanticNeighbor[]) {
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
            return _typeLabel(_sg._typeMap[r.relation_type] || { code: r.relation_type });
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

export function _degreeOfId(id: string) {
    var count = 0;
    _sg._renderLinks.forEach(function(l: SemanticGraphEdge) {
        if (endId(l.source) === id || endId(l.target) === id) count++;
    });
    return count;
}

export function _fillDetailMeta(d: SemanticGraphNode) {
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
                    '<span class="semantic-detail-bd-label">' + _escHtml(_typeLabel(_sg._typeMap[item.code] || { code: item.code })) + '</span>' +
                    '<span class="semantic-detail-bd-track"><i style="width:' + pct + '%;background:' + color + '"></i></span>' +
                    '<span class="semantic-detail-bd-val">' + item.weight + '</span></div>';
            });
            bdEl.innerHTML = html;
            bdWrap.hidden = false;
            if (bdCountEl) bdCountEl.textContent = String(breakdown.length);
        }
    }
}

export function _svgSize() {
    var node = _sg._svg && _sg._svg.node();
    return {
        width: node ? (node.clientWidth || Number(node.getAttribute('width')) || 800) : 800,
        height: node ? (node.clientHeight || Number(node.getAttribute('height')) || 560) : 560
    };
}

export function _themeBgColor() {
    try {
        var bg = window.getComputedStyle(document.documentElement).getPropertyValue('--bg').trim();
        if (bg) return bg;
        var bodyBg = window.getComputedStyle(document.body).backgroundColor;
        if (bodyBg && bodyBg !== 'rgba(0, 0, 0, 0)') return bodyBg;
    } catch (_e) { /* 忽略 */ }
    return '#ffffff';
}

export function _clearSvg() {
    if (_sg._simulation) {
        _sg._simulation.stop();
        _sg._simulation = null;
    }
    if (_sg._svg) {
        _sg._svg.selectAll('*').remove();
        _sg._svg.remove();
        _sg._svg = null;
    }
    _sg._rootG = _sg._hullsG = _sg._nodesG = _sg._edgesG = _sg._edgeHitG = null;
    _sg._linkEls = _sg._edgeHitEls = _sg._nodeEls = null;
    _sg._hullItems = [];
    _sg._pathStart = null;
    _sg._pathHighlight = null;
    _sg._hoverNode = null;
    _sg._currentZoomK = 1;
    _hideTooltip();
    _sg._zoom = null;
    _sg._renderNodes = [];
    _sg._renderLinks = [];
    _sg._dragBehavior = null;
}

export function _updatePositions() {
    if (_sg._nodeEls) {
        _sg._nodeEls.attr('transform', function(d: SemanticGraphNode) { return 'translate(' + d.x + ',' + d.y + ')'; });
    }
    if (_sg._linkEls) {
        _sg._linkEls.attr('d', function(d: SemanticGraphEdge) { return semanticEdgePath(d); });
    }
    if (_sg._edgeHitEls) {
        _sg._edgeHitEls.attr('d', function(d: SemanticGraphEdge) { return semanticEdgePath(d); });
    }
    _updateHulls();
}

export function _createNodeShape(sel: SemanticGraphSelection, d: SemanticGraphNode) {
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

export function _render(data: SemanticGraphData | null) {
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
    _sg._renderWidth = width;
    _sg._renderHeight = height;
    setSemanticNodeScale(_sg._layoutConfig.nodeScale);

    var svgEl: SemanticGraphSelection = window.d3.select(container)
        .append('svg')
        .attr('id', 'semantic-graph-svg')
        .attr('width', width)
        .attr('height', height)
        .style('display', 'block')
        .style('width', '100%')
        .style('height', '100%');
    _sg._svg = svgEl;

    _sg._zoom = window.d3.zoom()
        .scaleExtent([0.2, 6])
        .on('zoom', function(evt: { transform: { k: number } }) {
            _sg._currentZoomK = evt.transform.k;
            if (_sg._rootG) _sg._rootG.attr('transform', evt.transform);
            var pct = document.getElementById('semantic-graph-zoom-percent');
            if (pct) pct.textContent = Math.round(evt.transform.k * 100) + '%';
        });
    svgEl.call(_sg._zoom);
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

    _sg._rootG = svgEl.append('g').attr('class', 'semantic-graph-root');
    _sg._hullsG = _sg._rootG.append('g').attr('class', 'semantic-cluster-hulls');
    _sg._edgesG = _sg._rootG.append('g').attr('class', 'semantic-graph-edges');
    _sg._edgeHitG = _sg._rootG.append('g').attr('class', 'semantic-graph-edge-hits');
    _sg._nodesG = _sg._rootG.append('g').attr('class', 'semantic-graph-nodes');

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
    _sg._renderNodes = nodes;
    _sg._renderLinks = links;

    var layoutResult = buildSemanticSimulation(nodes, links, width, height, {
        layout: _sg._state.layout,
        density: _sg._layoutConfig.density,
        d3: window.d3
    });
    var simulation: any = layoutResult.simulation;
    _sg._simulation = simulation;

    // 聚类 / 类别分组底纹与分组标签
    if ((_sg._state.layout === 'cluster' || _sg._state.layout === 'category') && _sg._hullsG) {
        var hullsGroup = _sg._hullsG;
        Object.keys(layoutResult.groups).forEach(function(key: string, idx: number) {
            var color = _dimensionColor(_DIMENSION_ORDER[idx % _DIMENSION_ORDER.length]);
            var rect = hullsGroup.append('rect')
                .attr('class', 'semantic-cluster-hull')
                .attr('rx', 14).attr('ry', 14)
                .attr('stroke', color).attr('fill', color);
            var label = hullsGroup.append('text')
                .attr('class', 'semantic-cluster-label')
                .text(_groupDisplayName(key, _sg._state.layout));
            _sg._hullItems.push({
                key: key,
                nodes: layoutResult.groups[key],
                bbox: null,
                rect: rect,
                label: label
            });
        });
    }

    var linkEls = _sg._edgesG.selectAll('path.edge').data(links).enter().append('path')
        .attr('class', function(d: SemanticGraphEdge) { return 'edge' + (d.pending ? ' is-pending' : ''); })
        .attr('fill', 'none')
        .attr('stroke', function(d: SemanticGraphEdge) { return _edgeColor(d); })
        .attr('stroke-width', function(d: SemanticGraphEdge) { return _edgeWidth(d); })
        .attr('stroke-dasharray', function(d: SemanticGraphEdge) { return _edgeDash(d); })
        .attr('stroke-linecap', 'round')
        .style('opacity', function(d: SemanticGraphEdge) { return _edgeOpacity(d); });

    var edgeHitEls = _sg._edgeHitG.selectAll('path.edge-hit').data(links).enter().append('path')
        .attr('class', 'edge-hit')
        .attr('fill', 'none');
    _bindEdgeInteraction(edgeHitEls);

    var nodeEls = _sg._nodesG.selectAll('g').data(nodes).enter().append('g')
        .attr('class', function(d: SemanticGraphNode) { return 'semantic-graph-node semantic-graph-node-' + (d.kind || 'object'); })
        .style('cursor', 'pointer');
    nodeEls.each(function(this: unknown, d: SemanticGraphNode) {
        _createNodeShape(window.d3.select(this), d);
    });

    nodeEls.on('mouseenter', function(evt: MouseEvent, d: SemanticGraphNode) {
        _sg._hoverNode = d;
        _applyFocus();
        _showNodeTooltip(d, evt);
    }).on('mousemove', function(evt: MouseEvent) {
        _positionTooltip(evt);
    }).on('mouseleave', function(_evt: MouseEvent, d: SemanticGraphNode) {
        if (_sg._hoverNode !== d) return;
        _sg._hoverNode = null;
        _hideTooltip();
        _applyFocus();
    }).on('click', function(evt: MouseEvent, d: SemanticGraphNode) {
        evt.stopPropagation();
        _onNodeClick(d);
    }).on('dblclick', function(evt: MouseEvent, d: SemanticGraphNode) {
        evt.stopPropagation();
        _expandAround(d);
    });

    _sg._linkEls = linkEls;
    _sg._edgeHitEls = edgeHitEls;
    _sg._nodeEls = nodeEls;
    _sg._pathStart = null;

    _updatePositions();
    simulation.on('tick', _updatePositions);
    _attachSemanticDrag(nodeEls, simulation);
    computeAutoLabels(nodes, _sg._layoutConfig.labelMode);
    _applyFocus();
    _fitView(false);

    // 点击空白：取消焦点与详情；路径模式下回到选起点提示
    svgEl.on('click', function() {
        _sg._hoverNode = null;
        _hideTooltip();
        if (_sg._pathMode) {
            _sg._pathHighlight = null;
            _sg._pathStart = null;
            _pathHint(t('graph.semantic.pathStart'));
        }
        _sg._selectedNode = null;
        var panel = _neighborPanel();
        if (panel) panel.style.display = 'none';
        _applyFocus();
    });
    svgEl.on('dblclick', function() { _fitView(true); });
}

export function _highlight(activeNode: SemanticGraphNode | null) {
    if (activeNode) _sg._selectedNode = activeNode;
    _applyFocus();
}

export function _escHtml(s: any): string {
    return String(s == null ? '' : s)
        .replace(/&/g, '&amp;')
        .replace(/</g, '&lt;')
        .replace(/>/g, '&gt;')
        .replace(/"/g, '&quot;')
        .replace(/'/g, '&#39;');
}

export function _nodeKindLabel(kind?: string) {
    if (kind === 'concept') return t('graph.semantic.concept');
    if (kind === 'doc') return t('graph.semantic.doc');
    return t('graph.semantic.entity');
}

export function _typeDimension(code?: string) {
    var item = code ? _sg._typeMap[code] : null;
    return (item && item.dimension) || _FALLBACK_DIMENSION;
}

export function _dimensionLabel(dim: string) {
    var key = _DIMENSION_I18N[dim];
    return key ? t(key) : dim;
}

export function _localBreakdown(d: SemanticGraphNode): Array<{ code: string; weight: number }> {
    var counts: Record<string, number> = {};
    _sg._renderLinks.forEach(function(e: SemanticGraphEdge) {
        if (endId(e.source) !== d.id && endId(e.target) !== d.id) return;
        counts[e.relation_type] = (counts[e.relation_type] || 0) + (e.weight || 1);
    });
    return Object.keys(counts).map(function(code) {
        return { code: code, weight: counts[code] };
    }).sort(function(a, b) { return b.weight - a.weight; });
}

export function _shapeSwatchHtml(d: SemanticGraphNode, size: number) {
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

export function _graphTooltip(): HTMLElement | null {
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

export function _positionTooltip(evt: MouseEvent) {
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

export function _hideTooltip() {
    var el = document.getElementById('semantic-graph-tooltip');
    if (el) el.style.display = 'none';
}

export function _showNodeTooltip(d: SemanticGraphNode, evt: MouseEvent) {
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
                '<span class="semantic-tt-bd-label">' + _escHtml(_typeLabel(_sg._typeMap[item.code] || { code: item.code })) + '</span>' +
                '<span class="semantic-tt-bd-val">×' + item.weight + '</span></div>';
        });
        html += '</div>';
    }
    el.innerHTML = html;
    el.style.display = 'block';
    _positionTooltip(evt);
}

export function _showEdgeTooltip(link: SemanticGraphEdge, evt: MouseEvent) {
    var el = _graphTooltip();
    if (!el) return;
    var rt = _sg._typeMap[link.relation_type] || {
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

export function _neighborIdSet(id: string) {
    var set = new Set<string>();
    set.add(id);
    _sg._renderLinks.forEach(function(l: SemanticGraphEdge) {
        var s = endId(l.source), tt = endId(l.target);
        if (s === id) set.add(tt);
        if (tt === id) set.add(s);
    });
    return set;
}

export function _dimIndex(edge: SemanticGraphEdge) {
    var item = _sg._typeMap[edge.relation_type];
    var dim = item && item.dimension ? item.dimension : _FALLBACK_DIMENSION;
    var idx = _DIMENSION_ORDER.indexOf(dim);
    return idx >= 0 ? idx : _DIMENSION_ORDER.indexOf(_FALLBACK_DIMENSION);
}

export function _isDirectedEdge(edge: SemanticGraphEdge) {
    var item = edge ? _sg._typeMap[edge.relation_type] : null;
    return !item || item.directed !== false;
}

export function _updateHulls() {
    if (!_sg._hullItems.length || !_sg._hullsG) return;
    _sg._hullItems.forEach(function(item) {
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

export function _groupDisplayName(key: string, layout: SemanticLayoutMode) {
    if (layout === 'category') {
        if (key === 'doc') return t('graph.semantic.doc');
        if (key === 'concept') return t('graph.semantic.concept');
        if (key.indexOf('entity:') === 0) return t('graph.semantic.entity') + ' · ' + key.slice(7);
    }
    return key;
}

export function _updateStats(data: SemanticGraphData | null) {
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
    var hiddenCount = Object.keys(_sg._state.hiddenTypes).filter(function(k) { return _sg._state.hiddenTypes[k]; }).length;
    var relBadge = document.getElementById('semantic-graph-relation-badge');
    if (relBadge) {
        relBadge.textContent = hiddenCount ? String(hiddenCount) : '';
        relBadge.style.display = hiddenCount ? '' : 'none';
    }
}

export function _renderLegend(data: SemanticGraphData | null) {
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
        var item = _sg._typeMap[e.relation_type];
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

export function _showEmpty(message?: string) {
    _clearSvg();
    var container = _container();
    if (!container) return;
    container.style.display = 'block';
    container.innerHTML = '<div class="graph-empty" style="display:block;">' + _escHtml(message || t('graph.semantic.empty')) + '</div>';
}
