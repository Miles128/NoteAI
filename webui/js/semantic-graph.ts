// ============================================================================
// semantic-graph.ts —— 语义关系星云图薄协调器（I2 K2 拆分）
// 职责：数据加载/刷新、模式启停、请求参数构建，以及 window.SemanticGraphModule 与内联 onclick 全局入口挂载。
// 渲染：semantic-graph-renderer.ts；交互：semantic-graph-interactions.ts；工具栏：semantic-graph-toolbar.ts。
// 布局纯函数与 localStorage 配置：semantic-graph-layout.ts（localStorage 键与对外 DOM id/class 均未变）。
// ============================================================================
import { _clearSvg, _container, _graphBody, _render, _renderLegend, _sg, _showEmpty, _updateStats } from './semantic-graph-renderer';
import { _bindNeighborPanel, _disconnectGraphResize, _findNodeByObject, _hideNeighbors, _observeGraphResize, _pathHint, _selectNode, _setPathMode, clearCenter, locateObject, togglePathMode, zoomBy, zoomReset } from './semantic-graph-interactions';
import { _bindPendingPanel, _bindSemanticControls, _loadRelationTypes, _mergeObservedTypes, _renderFilterPanel, _syncSemanticControls, _updateLayoutLabel, cycleLayout, exportPng, exportSvg, setAllTypes, toggleExportMenu, togglePendingPanel, toggleRelationFilter, toggleScopeFilter } from './semantic-graph-toolbar';
import type { SemanticGraphDataResult, SemanticGraphRequest } from './semantic-graph-renderer';

export function t(key: string, params?: Record<string, string | number>) {
    return (window.t && window.t(key, params)) || key;
}

export function _resolveScope() {
    if (_sg._state.scope === 'doc') return 'doc';
    if (_sg._state.scope === 'all') return 'all';
    // auto：当前有打开文档则按文档，否则全库
    var current = window.AppState && window.AppState.selectedFilePath;
    return current ? 'doc' : 'all';
}

export function _currentFilePath() {
    return window.AppState && window.AppState.selectedFilePath;
}

export function _buildRequest(): SemanticGraphRequest {
    var scope = _resolveScope();
    var req: SemanticGraphRequest = {
        scope: scope,
        limit: _sg._state.limit,
        include_docs: _sg._state.includeDocs
    };
    var currentPath = _currentFilePath();
    if (scope !== 'all' && currentPath) {
        req.filter = currentPath;
    }
    if (_sg._state.centerId) req.center_id = _sg._state.centerId;
    return req;
}

export async function load() {
    await window.loadLazyScript('d3.min.js').catch(function() { return false; });
    await _loadRelationTypes();
    _bindNeighborPanel();
    _bindPendingPanel();
    _bindSemanticControls();
    _syncSemanticControls();
    _updateLayoutLabel();
    const container = _container();
    if (!container) return;
    _sg._state.error = null;
    _sg._state.loading = true;
    var loading = document.getElementById('graph-loading');
    if (loading) loading.style.display = 'block';

    var req = _buildRequest();
    if (!window.api || !window.api.getSemanticGraphData) {
        _showEmpty('API 未就绪');
        if (loading) loading.style.display = 'none';
        return;
    }
    window.api.getSemanticGraphData(req).then(function(result: SemanticGraphDataResult) {
        _sg._state.loading = false;
        if (loading) loading.style.display = 'none';
        if (!result || !result.success) {
            _showEmpty((result && result.message) || t('graph.semantic.empty'));
            return;
        }
        _sg._data = result;
        _mergeObservedTypes(result);
        container.innerHTML = '';
        _render(result);
        _updateStats(result);
        _renderLegend(result);
        if (_sg._pendingFocus) {
            var focusId = _sg._pendingFocus;
            _sg._pendingFocus = null;
            var focusNode = _findNodeByObject(focusId);
            if (focusNode) _selectNode(focusNode);
        }
        var filterPanel = document.getElementById('semantic-relation-filter');
        if (filterPanel && filterPanel.style.display !== 'none') _renderFilterPanel();
        if (_sg._pathMode) _pathHint(t('graph.semantic.pathStart'));
    }).catch(function(err) {
        _sg._state.loading = false;
        if (loading) loading.style.display = 'none';
        _showEmpty('加载失败: ' + (err && err.message ? err.message : String(err)));
    });
}

export function refresh() {
    var limitEl = document.getElementById('semantic-graph-limit') as HTMLInputElement | null;
    var scopeEl = document.getElementById('semantic-graph-scope') as HTMLSelectElement | null;
    var docsEl = document.getElementById('semantic-graph-docs') as HTMLInputElement | null;
    if (limitEl) _sg._state.limit = parseInt(limitEl.value, 10) || 80;
    if (scopeEl) _sg._state.scope = scopeEl.value || 'auto';
    if (docsEl) _sg._state.includeDocs = !!docsEl.checked;
    load();
}

export function setModeActive(active: boolean) {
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
