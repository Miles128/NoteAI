// ============================================================================
// semantic-graph-layout.ts —— 语义图谱布局 / 几何 / 标签纯函数模块
// 职责：
//   - 紧凑度配置持久化（Storage）
//   - 节点半径 / 边宽 / 曲线路径几何
//   - 四种宏观布局（紧凑星云 / 分层 / 主题聚类 / 类别分组）的确定性种子与力导向参数
//   - 自动适配视口 transform、标签自动避让与焦点标签冲突消解
// 设计：不持有 DOM / 全局图谱状态，仅依赖传入节点数组与 window.d3（调用时可用），
//       便于独立推理与后续单测。DOM 渲染、事件与面板仍由 semantic-graph.ts 负责。
// ============================================================================

export type SemanticLayoutMode = 'force' | 'hierarchy' | 'cluster' | 'category';
export type SemanticLabelMode = 'auto' | 'all' | 'none';

export interface SemanticLayoutConfig {
    /** 紧凑度 20~100：越大距离 / 斥力 / 碰撞半径越小 */
    density: number;
    /** 节点大小缩放：1.0 为当前默认基准（旧基准的 80%），可调范围 0.5~1.8 */
    nodeScale: number;
    labelMode: SemanticLabelMode;
}

/** 旧节点半径基准 → 当前默认基准（旧基准的 80%），使界面默认显示 100% */
const NODE_SIZE_BASE_SCALE = 0.8;

export const SEMANTIC_LAYOUT_MODES: SemanticLayoutMode[] = ['force', 'hierarchy', 'cluster', 'category'];
export const DEFAULT_SEMANTIC_LAYOUT_CONFIG: SemanticLayoutConfig = {
    density: 60,
    nodeScale: 1.0,
    labelMode: 'auto',
};

const STORAGE_KEY_FALLBACK = 'noteai.semanticGraphLayout.v3';

export function clampNum(v: number, lo: number, hi: number): number {
    return Math.max(lo, Math.min(hi, v));
}

export function loadSemanticLayoutConfig(): SemanticLayoutConfig {
    var cfg: SemanticLayoutConfig = Object.assign({}, DEFAULT_SEMANTIC_LAYOUT_CONFIG);
    try {
        var key = (window.Storage && window.Storage.KEYS && (window.Storage.KEYS as any).GRAPH_SEMANTIC_LAYOUT) || STORAGE_KEY_FALLBACK;
        var saved = window.Storage.getItem(key, null, { silent: true }) as any;
        if (saved && typeof saved === 'object') {
            var density = Number(saved.density);
            if (Number.isFinite(density)) cfg.density = clampNum(Math.round(density), 20, 100);
            var nodeScale = Number(saved.nodeScale);
            if (Number.isFinite(nodeScale)) cfg.nodeScale = clampNum(nodeScale, 0.5, 1.8);
            if (saved.labelMode === 'auto' || saved.labelMode === 'all' || saved.labelMode === 'none') {
                cfg.labelMode = saved.labelMode;
            }
        }
    } catch (_e) { /* 忽略存储异常，使用默认值 */ }
    setSemanticNodeScale(cfg.nodeScale);
    return cfg;
}

export function saveSemanticLayoutConfig(cfg: SemanticLayoutConfig): void {
    try {
        var key = (window.Storage && window.Storage.KEYS && (window.Storage.KEYS as any).GRAPH_SEMANTIC_LAYOUT) || STORAGE_KEY_FALLBACK;
        window.Storage.setItem(key, {
            density: clampNum(Math.round(Number(cfg.density) || DEFAULT_SEMANTIC_LAYOUT_CONFIG.density), 20, 100),
            nodeScale: clampNum(Number(cfg.nodeScale) || DEFAULT_SEMANTIC_LAYOUT_CONFIG.nodeScale, 0.5, 1.8),
            labelMode: cfg.labelMode,
        }, { silent: true });
    } catch (_e) { /* 忽略存储异常 */ }
}

var _nodeScale = DEFAULT_SEMANTIC_LAYOUT_CONFIG.nodeScale;

/** 更新节点大小缩放（1.0 = 当前默认基准 / 旧基准的 80%） */
export function setSemanticNodeScale(scale: number): void {
    var n = Number(scale);
    _nodeScale = Number.isFinite(n) ? clampNum(n, 0.5, 1.8) : DEFAULT_SEMANTIC_LAYOUT_CONFIG.nodeScale;
}

/** UI 紧凑度（20~100）→ 力导向缩放系数（越小越紧凑） */
export function compactFactor(density: number): number {
    return 1.6 - clampNum(density, 20, 100) / 100 * 0.9;
}

export function endId(v: any): string {
    return typeof v === 'object' && v ? String(v.id) : String(v);
}

/** 语义图节点半径：默认基准（旧实现的 80%）× nodeScale（默认 100%） */
export function semanticNodeRadius(d: any): number {
    var count = Number(d && d.count) || 1;
    var base: number;
    if (d && d.kind === 'doc') {
        base = Math.max(2.4, Math.min(4.4, 1.8 + Math.sqrt(count) * 0.34));
    } else {
        base = Math.max(3.8, Math.min(10.2, 2.6 + Math.sqrt(count) * 0.94));
    }
    return base * NODE_SIZE_BASE_SCALE * _nodeScale;
}

export function semanticEdgeWidth(weight: any): number {
    return Math.max(0.65, Math.min(1.9, 0.5 + Math.sqrt(Number(weight) || 1) * 0.3));
}

export function semanticBaseEdgeOpacity(link: any): number {
    return link && link.pending ? 0.34 : 0.46;
}

function hashString(s: string): number {
    var h = 2166136261;
    for (var i = 0; i < s.length; i++) {
        h ^= s.charCodeAt(i);
        h = Math.imul(h, 16777619);
    }
    return h >>> 0;
}

/** 确定性微曲率：同一条边每次渲染位置稳定，避免多条平行边完全重叠 */
export function edgeCurveOffset(link: any): number {
    var h = hashString(endId(link.source) + '>' + endId(link.target) + ':' + (link.relation_type || ''));
    return ((h % 7) - 3) * 1.15;
}

/** 二次贝塞尔边路径：端点按节点半径裁剪，焦点边按箭头额外留空 */
export function semanticEdgePath(link: any): string {
    var s = link && link.source;
    var t = link && link.target;
    if (!s || !t || typeof s !== 'object' || typeof t !== 'object') return '';
    if (typeof s.x !== 'number' || typeof t.x !== 'number') return '';
    var dx = t.x - s.x;
    var dy = t.y - s.y;
    var dist = Math.hypot(dx, dy) || 1;
    var rs = semanticNodeRadius(s) + 1.2;
    var rt = semanticNodeRadius(t) + 1.2 + (link._arrow ? 4.6 : 0);
    var trimS = Math.min(rs, dist * 0.4);
    var trimT = Math.min(rt, dist * 0.4);
    var x1 = s.x + (dx / dist) * trimS;
    var y1 = s.y + (dy / dist) * trimS;
    var x2 = t.x - (dx / dist) * trimT;
    var y2 = t.y - (dy / dist) * trimT;
    var c = typeof link._curve === 'number' ? link._curve : 0;
    var mx = (x1 + x2) / 2 - (dy / dist) * c;
    var my = (y1 + y2) / 2 + (dx / dist) * c;
    return 'M' + x1 + ',' + y1 + ' Q' + mx + ',' + my + ' ' + x2 + ',' + y2;
}

/** 分层布局：沿 IS_A / PART_OF 求层级（最多 8 层，环自然截断） */
export function hierarchyLevels(nodes: any[], links: any[]): Record<string, number> {
    var parents: Record<string, string[]> = {};
    nodes.forEach(function (n: any) { parents[n.id] = []; });
    links.forEach(function (l: any) {
        if (l.relation_type !== 'IS_A' && l.relation_type !== 'PART_OF') return;
        var source = endId(l.source);
        var target = endId(l.target);
        if (parents[source] && parents[target]) parents[source].push(target);
    });
    var levels: Record<string, number> = {};
    nodes.forEach(function (n: any) { levels[n.id] = 0; });
    for (var pass = 0; pass < 8; pass++) {
        var changed = false;
        nodes.forEach(function (n: any) {
            (parents[n.id] || []).forEach(function (parent: string) {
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

export function categoryKey(n: any): string {
    if (n.kind === 'doc') return 'doc';
    if (n.kind === 'concept') return 'concept';
    return 'entity:' + (n.entity_type || 'other');
}

export function groupKeyOf(n: any, layout: string): string {
    if (layout === 'category') return categoryKey(n);
    return n.topic || '其他';
}

/** 紧凑网格中心：列数按组数开方取整，间距按最大组节点数估算，避免铺满画布造成留白 */
function compactGridCenters(keys: string[], groups: Record<string, any[]>, width: number, height: number) {
    var n = keys.length;
    var cols = Math.max(1, Math.ceil(Math.sqrt(n)));
    var rows = Math.max(1, Math.ceil(n / cols));
    var maxNodes = 1;
    keys.forEach(function (k) { maxNodes = Math.max(maxNodes, (groups[k] || []).length); });
    var cell = Math.max(128, 104 + 15 * Math.sqrt(maxNodes));
    var gapX = cell * 1.1;
    var gapY = cell * 0.92;
    var centers: Record<string, { x: number; y: number }> = {};
    keys.forEach(function (key, i) {
        var col = i % cols;
        var row = Math.floor(i / cols);
        centers[key] = {
            x: width / 2 + (col - (cols - 1) / 2) * gapX,
            y: height / 2 + (row - (rows - 1) / 2) * gapY,
        };
    });
    return centers;
}

var GOLDEN_ANGLE = Math.PI * (3 - Math.sqrt(5));

export interface SemanticSimulationOptions {
    layout: SemanticLayoutMode;
    density: number;
    d3: any;
}

export interface SemanticSimulationResult {
    simulation: any;
    layout: SemanticLayoutMode;
    groups: Record<string, any[]>;
    centers: Record<string, { x: number; y: number }>;
}

/**
 * 构建并同步预跑力导向模拟（确定性种子 + 紧凑参数）。
 * 预跑结束后 simulation 处于停止状态；调用方接上 tick 后可在拖拽时 alpha(0.32).restart() 热启动。
 */
export function buildSemanticSimulation(
    nodes: any[],
    links: any[],
    width: number,
    height: number,
    options: SemanticSimulationOptions
): SemanticSimulationResult {
    var d3 = options.d3;
    var layout: SemanticLayoutMode = options.layout || 'force';
    var compact = compactFactor(options.density);
    var cx = width / 2;
    var cy = height / 2;
    var degree: Record<string, number> = {};
    nodes.forEach(function (n: any) { degree[n.id] = 0; });
    links.forEach(function (l: any) {
        degree[endId(l.source)] = (degree[endId(l.source)] || 0) + 1;
        degree[endId(l.target)] = (degree[endId(l.target)] || 0) + 1;
        l._curve = edgeCurveOffset(l);
        l._arrow = false;
    });
    nodes.forEach(function (n: any) { n._deg = degree[n.id] || 0; });

    var levels: Record<string, number> | null = null;
    var centers: Record<string, { x: number; y: number }> = {};
    var groups: Record<string, any[]> = {};

    if (layout === 'hierarchy') {
        levels = hierarchyLevels(nodes, links);
        var topH = 64;
        var bottomH = Math.max(topH + 60, height - 64);
        var maxLevel = 0;
        nodes.forEach(function (n: any) { maxLevel = Math.max(maxLevel, (levels as Record<string, number>)[n.id] || 0); });
        var stepH = maxLevel > 0 ? (bottomH - topH) / maxLevel : 0;
        var byLevel: Record<number, any[]> = {};
        nodes.forEach(function (n: any) {
            var lv = (levels as Record<string, number>)[n.id] || 0;
            (byLevel[lv] = byLevel[lv] || []).push(n);
        });
        Object.keys(byLevel).forEach(function (lv) {
            var list = byLevel[Number(lv)];
            var span = Math.min(width * 0.52, 96 * Math.sqrt(list.length));
            list.forEach(function (n: any, idx: number) {
                var t = list.length > 1 ? (idx / (list.length - 1) - 0.5) : 0;
                var h = hashString(n.id);
                n.x = cx + t * span + (((h % 17) - 8) * 1.6);
                n.y = topH + ((levels as Record<string, number>)[n.id] || 0) * stepH + (((h >> 5) % 13) - 6) * 1.4;
            });
        });
    } else if (layout === 'cluster' || layout === 'category') {
        var keyList: string[] = [];
        nodes.forEach(function (n: any) {
            var key = groupKeyOf(n, layout);
            if (!groups[key]) { groups[key] = []; keyList.push(key); }
            groups[key].push(n);
        });
        keyList.sort(function (a, b) { return groups[b].length - groups[a].length; });
        centers = compactGridCenters(keyList, groups, width, height);
        keyList.forEach(function (key) {
            var c = centers[key];
            var list = groups[key];
            list.forEach(function (n: any, i: number) {
                var baseR = Math.max(26, Math.min(90, 16 + 5.5 * Math.sqrt(list.length)));
                var r = baseR * Math.sqrt((i + 0.5) / Math.max(1, list.length));
                var angle = i * GOLDEN_ANGLE + (hashString(key) % 360) * 0.01;
                n.x = c.x + Math.cos(angle) * r;
                n.y = c.y + Math.sin(angle) * r;
            });
        });
    } else {
        // 紧凑星云：确定性黄金角种子
        var seedR = Math.min(width, height) * 0.24;
        nodes.forEach(function (n: any, i: number) {
            var h = hashString(n.id);
            var jitter = 0.82 + (h % 100) / 500;
            var t = (i + 0.5) / Math.max(1, nodes.length);
            var r = seedR * Math.sqrt(t) * jitter;
            var angle = i * GOLDEN_ANGLE + ((h >> 3) % 31) * 0.001;
            n.x = cx + Math.cos(angle) * r;
            n.y = cy + Math.sin(angle) * r;
        });
    }

    var simulation: any = d3.forceSimulation(nodes);
    var LINK_BASE = 34;
    var LINK_WEIGHT_DIV = 20;
    var CHARGE_BASE = 34;
    var CHARGE_DEG_COEF = 6;
    var CHARGE_DISTANCE_MAX = 240;
    var COLLIDE_PAD = 5;
    var GRAVITY = 0.085;
    var ALPHA_DECAY = 0.035;
    var VELOCITY_DECAY = 0.38;

    if (layout === 'hierarchy') {
        var top = 64;
        var bottom = Math.max(top + 60, height - 64);
        var maxLv = 0;
        nodes.forEach(function (n: any) { maxLv = Math.max(maxLv, (levels as Record<string, number>)[n.id] || 0); });
        var step = maxLv > 0 ? (bottom - top) / maxLv : 0;
        simulation
            .force('link', d3.forceLink(links).id(function (d: any) { return d.id; })
                .distance(function (l: any) { return (24 + 12 / (1 + Math.sqrt(l.weight || 1))) * compact; })
                .strength(0.42))
            .force('charge', d3.forceManyBody()
                .strength(function (d: any) { return -(11 + 3 * Math.sqrt(d._deg || 1)) * compact; })
                .distanceMax(180 * compact))
            .force('collide', d3.forceCollide()
                .radius(function (d: any) { return semanticNodeRadius(d) + 4 * compact; })
                .strength(0.85).iterations(2))
            .force('layerY', d3.forceY(function (d: any) {
                return top + ((levels as Record<string, number>)[d.id] || 0) * step;
            }).strength(0.62))
            .force('layerX', d3.forceX(cx).strength(0.055))
            .alphaDecay(ALPHA_DECAY)
            .velocityDecay(VELOCITY_DECAY);
    } else if (layout === 'cluster' || layout === 'category') {
        var groupKeyById: Record<string, string> = {};
        nodes.forEach(function (n: any) { groupKeyById[n.id] = groupKeyOf(n, layout); });
        var sameGroup = function (l: any) {
            return groupKeyById[endId(l.source)] === groupKeyById[endId(l.target)];
        };
        simulation
            .force('link', d3.forceLink(links).id(function (d: any) { return d.id; })
                .distance(function (l: any) {
                    return (sameGroup(l) ? 23 + 10 / (1 + Math.sqrt(l.weight || 1)) : 46) * compact;
                })
                .strength(function (l: any) { return sameGroup(l) ? 0.56 : 0.025; }))
            .force('charge', d3.forceManyBody()
                .strength(function (d: any) { return -(11 + 3.2 * Math.sqrt(d._deg || 1)) * compact; })
                .distanceMax(160 * compact))
            .force('collide', d3.forceCollide()
                .radius(function (d: any) { return semanticNodeRadius(d) + 4.2 * compact; })
                .strength(0.92).iterations(2))
            .force('clusterX', d3.forceX(function (d: any) {
                var c = centers[groupKeyOf(d, layout)];
                return c ? c.x : cx;
            }).strength(0.46))
            .force('clusterY', d3.forceY(function (d: any) {
                var c = centers[groupKeyOf(d, layout)];
                return c ? c.y : cy;
            }).strength(0.46))
            .alphaDecay(ALPHA_DECAY)
            .velocityDecay(VELOCITY_DECAY);
    } else {
        simulation
            .force('link', d3.forceLink(links).id(function (d: any) { return d.id; })
                .distance(function (l: any) {
                    return (LINK_BASE + LINK_WEIGHT_DIV / (1 + Math.sqrt(l.weight || 1))) * compact;
                })
                .strength(function (l: any) { return l.pending ? 0.38 : 0.58; }))
            .force('charge', d3.forceManyBody()
                .strength(function (d: any) { return -(CHARGE_BASE + CHARGE_DEG_COEF * Math.sqrt(d._deg || 1)) * compact; })
                .distanceMax(CHARGE_DISTANCE_MAX * compact))
            .force('collide', d3.forceCollide()
                .radius(function (d: any) { return semanticNodeRadius(d) + COLLIDE_PAD * compact; })
                .strength(0.9).iterations(2))
            .force('centerX', d3.forceX(cx).strength(GRAVITY))
            .force('centerY', d3.forceY(cy).strength(GRAVITY))
            .alphaDecay(ALPHA_DECAY)
            .velocityDecay(VELOCITY_DECAY);
    }

    simulation.stop();
    var ticks = nodes.length > 180 ? 230 : 300;
    simulation.tick(ticks);
    return { simulation: simulation, layout: layout, groups: groups, centers: centers };
}

export interface HullBox {
    x1: number;
    y1: number;
    x2: number;
    y2: number;
}

export interface FitViewOptions {
    padding?: number;
    maxScale?: number;
    minScale?: number;
    hulls?: HullBox[];
    includesLabels?: boolean;
}

/** 计算包含节点与（可选）分组底纹的适配 transform */
export function semanticFitTransform(
    nodes: any[],
    width: number,
    height: number,
    options?: FitViewOptions
): any {
    var opts = options || {};
    var x1 = Infinity, y1 = Infinity, x2 = -Infinity, y2 = -Infinity;
    nodes.forEach(function (n: any) {
        if (typeof n.x !== 'number' || typeof n.y !== 'number') return;
        var r = semanticNodeRadius(n) + 8;
        x1 = Math.min(x1, n.x - r - 8);
        x2 = Math.max(x2, n.x + r + 8);
        y1 = Math.min(y1, n.y - r - 8);
        y2 = Math.max(y2, n.y + r + (opts.includesLabels === false ? 6 : 18));
    });
    (opts.hulls || []).forEach(function (b: HullBox) {
        x1 = Math.min(x1, b.x1 - 20);
        y1 = Math.min(y1, b.y1 - 46);
        x2 = Math.max(x2, b.x2 + 20);
        y2 = Math.max(y2, b.y2 + 18);
    });
    if (!Number.isFinite(x1) || !Number.isFinite(y1)) {
        return window.d3.zoomIdentity;
    }
    var bw = Math.max(60, x2 - x1);
    var bh = Math.max(60, y2 - y1);
    var pad = typeof opts.padding === 'number' ? opts.padding : 44;
    var usableW = Math.max(60, width - pad * 2);
    var usableH = Math.max(60, height - pad * 2);
    var rawScale = Math.min(usableW / bw, usableH / bh);
    var maxScale = typeof opts.maxScale === 'number' ? opts.maxScale : 1.85;
    var minScale = typeof opts.minScale === 'number' ? opts.minScale : 0.2;
    var scale = clampNum(rawScale, minScale, maxScale);
    var midX = (x1 + x2) / 2;
    var midY = (y1 + y2) / 2;
    return window.d3.zoomIdentity
        .translate(width / 2, height / 2)
        .scale(scale)
        .translate(-midX, -midY);
}

function textWidthEstimate(shownName: string, fs: number): number {
    var width = 0;
    Array.from(shownName).forEach(function (ch: string) {
        width += /[\u2e80-\u9fff]/.test(ch) ? 10 : 5.7;
    });
    return width * (fs / 10) + 4;
}

export function semanticShortName(name: any, maxChars?: number): string {
    var chars = Array.from(String(name || ''));
    var max = maxChars || 11;
    return chars.length > max ? chars.slice(0, max - 1).join('') + '…' : chars.join('');
}

export function semanticLabelFontSize(d: any): number {
    if (d && d.kind === 'doc') return 9;
    var hub = (d && d._deg >= 4) || (d && Number(d.count) >= 20);
    return hub ? 10 : 9.5;
}

export function semanticIsHubLabel(d: any): boolean {
    return !!((d && d._deg >= 4) || (d && Number(d.count) >= 20));
}

function boxOverlap(a: any, b: any): boolean {
    return a.x1 < b.x2 && a.x2 > b.x1 && a.y1 < b.y2 && a.y2 > b.y1;
}

function labelBoxFor(d: any): any {
    var fs = semanticLabelFontSize(d);
    var shown = semanticShortName(d.name, 11);
    var width = textWidthEstimate(shown, fs);
    var r = semanticNodeRadius(d);
    return {
        x1: (d.x || 0) - width / 2,
        y1: (d.y || 0) + r + 3,
        x2: (d.x || 0) + width / 2,
        y2: (d.y || 0) + r + 15,
    };
}

/** 自动标签：按“出现次数 + 度数”优先级贪心避让，同时避开节点圆 */
export function computeAutoLabels(nodes: any[], labelMode: SemanticLabelMode): void {
    nodes.forEach(function (n: any) { n._autoLabel = false; });
    if (labelMode === 'all') {
        nodes.forEach(function (n: any) { n._autoLabel = true; });
        return;
    }
    if (labelMode === 'none') return;
    var candidates = nodes.slice().sort(function (a: any, b: any) {
        var pa = (Number(a.count) || 0) * 1.1 + (a._deg || 0) * 4.5 + (a.kind === 'concept' ? 2 : 0);
        var pb = (Number(b.count) || 0) * 1.1 + (b._deg || 0) * 4.5 + (b.kind === 'concept' ? 2 : 0);
        return pb - pa;
    });
    var accepted: any[] = [];
    var nodeBoxes = nodes.map(function (n: any) {
        var r = semanticNodeRadius(n) + 1;
        return { x1: (n.x || 0) - r, y1: (n.y || 0) - r, x2: (n.x || 0) + r, y2: (n.y || 0) + r, id: n.id };
    });
    candidates.forEach(function (n: any) {
        if (n.kind === 'doc') return;
        if (!((Number(n.count) || 0) >= 9 || (n._deg || 0) >= 3)) return;
        var box = labelBoxFor(n);
        for (var i = 0; i < accepted.length; i++) {
            if (boxOverlap(box, accepted[i])) return;
        }
        for (var j = 0; j < nodeBoxes.length; j++) {
            if (nodeBoxes[j].id === n.id) continue;
            if (boxOverlap(box, nodeBoxes[j])) return;
        }
        accepted.push(box);
        n._autoLabel = true;
    });
}

/** 焦点模式（悬停 / 选中）下的标签：焦点必显，邻居按优先级避让冲突 */
export function computeFocusLabelSet(nodes: any[], focusSet: Set<string>, focusId: string): Set<string> {
    var shown = new Set<string>();
    var boxes: any[] = [];
    var tryAdd = function (d: any, force: boolean) {
        var box = labelBoxFor(d);
        if (!force) {
            for (var i = 0; i < boxes.length; i++) {
                if (boxOverlap(box, boxes[i])) return;
            }
        }
        boxes.push(box);
        shown.add(d.id);
    };
    var focusNode: any = null;
    nodes.forEach(function (n: any) { if (n.id === focusId) focusNode = n; });
    if (focusNode) tryAdd(focusNode, true);
    var neighbors = nodes.filter(function (n: any) { return focusSet.has(n.id) && n.id !== focusId; })
        .sort(function (a: any, b: any) {
            var pa = (Number(a.count) || 0) * 1.1 + (a._deg || 0) * 4.5;
            var pb = (Number(b.count) || 0) * 1.1 + (b._deg || 0) * 4.5;
            return pb - pa;
        });
    neighbors.forEach(function (n: any) { tryAdd(n, false); });
    return shown;
}
