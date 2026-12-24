// ============================================================================
// semantic-graph-interactions.ts —— 语义星云图交互（I2 K2 拆分）
// 职责：缩放/平移/拖拽、点选与详情面板、邻居展开/跳转、邻居高亮、最短路径模式、resize 观察。
// 状态：统一读写 renderer 导出的共享状态袋 _sg，跨模块渲染调用经 ES import。
// ============================================================================
import { _PATH_COLOR, _container, _dimIndex, _edgeColor, _edgeDash, _edgeOpacity, _edgeWidth, _fillDetailMeta, _graphBody, _hideTooltip, _isDirectedEdge, _neighborIdSet, _nodeColor, _positionTooltip, _render, _renderLegend, _renderNeighbors, _sg, _showEdgeTooltip, _updatePositions, _updateStats } from './semantic-graph-renderer';
import { refresh, t } from './semantic-graph';
import { _relationTypes, _showPendingForEdge, togglePendingPanel } from './semantic-graph-toolbar';
import type { SemanticGraphEdge, SemanticGraphNode, SemanticGraphPathHop, SemanticGraphPathResult, SemanticGraphSelection, SemanticNeighbor, SemanticNeighborsRequest, SemanticNeighborsResult, SemanticRelationType } from './semantic-graph-renderer';
import { semanticEdgePath, semanticFitTransform, computeFocusLabelSet, endId } from './semantic-graph-layout';

export function _neighborPanel() {
    return document.getElementById('semantic-neighbor-panel');
}

export function _hideNeighbors() {
    var panel = _neighborPanel();
    if (panel) panel.style.display = 'none';
    _sg._selectedNode = null;
    _hideTooltip();
    _applyFocus();
}

export function _bindNeighborPanel() {
    var panel = _neighborPanel();
    if (!panel || panel.dataset.bound === '1') return;
    panel.dataset.bound = '1';
    var closeBtn = document.getElementById('semantic-neighbor-close');
    if (closeBtn) closeBtn.addEventListener('click', function() { _hideNeighbors(); });
    var openBtn = document.getElementById('semantic-neighbor-open');
    if (openBtn) openBtn.addEventListener('click', function() {
        var selected = _sg._selectedNode;
        if (selected && _isObjectKind(selected.kind)) _openInWorkbench(selected.kind, selected.object_id);
    });
    var expandBtn = document.getElementById('semantic-neighbor-expand');
    if (expandBtn) expandBtn.addEventListener('click', function() {
        var selected = _sg._selectedNode;
        if (selected) _expandAround(selected);
    });
    var resetBtn = document.getElementById('semantic-neighbor-reset');
    if (resetBtn) resetBtn.addEventListener('click', function() { clearCenter(); });
}

export function _findNodeByObject(objectId?: string) {
    var nodes = (_sg._data && _sg._data.nodes) || [];
    for (var i = 0; i < nodes.length; i++) {
        if (nodes[i].kind !== 'doc' && nodes[i].object_id === objectId) return nodes[i];
    }
    return null;
}

export function _isObjectKind(kind: string | undefined): kind is 'entity' | 'concept' {
    return kind === 'entity' || kind === 'concept';
}

export function _openInWorkbench(kind: 'entity' | 'concept', objectId?: string) {
    if (!objectId) return;
    if (window.SemanticWorkbenchModule && window.SemanticWorkbenchModule.openObject) {
        window.SemanticWorkbenchModule.openObject(kind, objectId);
    }
}

export function _selectNode(d: SemanticGraphNode) {
    _sg._selectedNode = d;
    _applyFocus();
    if (d.kind === 'entity' || d.kind === 'concept') _showNeighbors(d);
}

export function _navigateNeighbor(nb: SemanticNeighbor) {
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

export function _showNeighbors(d: SemanticGraphNode) {
    if (!d || !d.object_id || (d.kind !== 'entity' && d.kind !== 'concept')) return;
    var panel = _neighborPanel();
    var listEl = document.getElementById('semantic-neighbor-list');
    if (!panel || !listEl) return;
    var list: HTMLElement = listEl;
    _sg._selectedNode = d;
    togglePendingPanel(false);
    panel.style.display = 'flex';
    _fillDetailMeta(d);
    var resetBtn = document.getElementById('semantic-neighbor-reset');
    if (resetBtn) resetBtn.style.display = _sg._state.centerId ? '' : 'none';
    list.textContent = '';
    var loading = document.createElement('div');
    loading.className = 'semantic-neighbor-empty';
    loading.textContent = t('common.loading');
    list.appendChild(loading);
    if (!window.api || !window.api.getSemanticNeighbors) return;

    var req: SemanticNeighborsRequest = { object_id: d.object_id, include_pending: true, limit: 50 };
    var activeTypes = _relationTypes()
        .filter(function(item: SemanticRelationType) { return !_sg._state.hiddenTypes[item.code]; })
        .map(function(item: SemanticRelationType) { return item.code; });
    if (_sg._state.relationTypes && activeTypes.length) req.relation_types = activeTypes;

    window.api.getSemanticNeighbors(req).then(function(result: SemanticNeighborsResult) {
        if (_sg._selectedNode !== d) return;
        list.textContent = '';
        if (!result || !result.success) throw new Error((result && result.message) || t('common.unknownError'));
        var neighbors = result.neighbors || [];
        _renderNeighbors(list, neighbors);
        var neighborCountEl = document.getElementById('semantic-neighbor-count');
        if (neighborCountEl) neighborCountEl.textContent = String(neighbors.length);
    }).catch(function(err: Error) {
        if (_sg._selectedNode !== d) return;
        list.textContent = '';
        var errorEl = document.createElement('div');
        errorEl.className = 'semantic-neighbor-empty';
        errorEl.textContent = String((err && err.message) || err);
        list.appendChild(errorEl);
    });
}

export function _expandAround(d: SemanticGraphNode) {
    if (!d || !d.object_id || (d.kind !== 'entity' && d.kind !== 'concept')) return;
    _sg._state.centerId = String(d.object_id);
    _sg._state.scope = 'all';
    var scopeEl = document.getElementById('semantic-graph-scope') as HTMLSelectElement | null;
    if (scopeEl) scopeEl.value = 'all';
    _sg._pendingFocus = String(d.object_id);
    refresh();
}

export function clearCenter() {
    _sg._state.centerId = '';
    _sg._pendingFocus = null;
    _hideNeighbors();
    refresh();
}

export function locateObject(kind: string, objectId: string) {
    if (!objectId) return;
    if (window.SemanticWorkbenchModule && window.SemanticWorkbenchModule.deactivate) {
        window.SemanticWorkbenchModule.deactivate();
    }
    _sg._state.scope = 'all';
    _sg._state.centerId = String(objectId);
    _sg._pendingFocus = String(objectId);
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

export function _fitView(animated?: boolean) {
    if (!_sg._svg || !_sg._zoom || !_sg._renderNodes.length) return;
    var hullBoxes: Array<{ x1: number; y1: number; x2: number; y2: number }> = [];
    _sg._hullItems.forEach(function(item) {
        if (item.bbox) hullBoxes.push(item.bbox);
    });
    var tr = semanticFitTransform(_sg._renderNodes, _sg._renderWidth, _sg._renderHeight, {
        includesLabels: _sg._layoutConfig.labelMode !== 'none',
        hulls: hullBoxes
    });
    if (animated) {
        _sg._svg.transition().duration(420).call(_sg._zoom.transform, tr);
    } else {
        _sg._svg.call(_sg._zoom.transform, tr);
    }
}

export function _attachSemanticDrag(nodeEls: SemanticGraphSelection, simulation: any) {
    if (!window.d3 || !window.d3.drag) return;
    _sg._dragBehavior = window.d3.drag()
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
    nodeEls.call(_sg._dragBehavior);
}

export function _zoomToNode(d: SemanticGraphNode) {
    if (!_sg._svg || !_sg._zoom || typeof d.x !== 'number' || typeof d.y !== 'number') return;
    var scale = Math.max(0.9, Math.min(1.6, (_sg._currentZoomK || 1) * 1.05));
    var tr = window.d3.zoomIdentity
        .translate(_sg._renderWidth / 2, _sg._renderHeight / 2)
        .scale(scale)
        .translate(-d.x, -d.y);
    _sg._svg.transition().duration(420).call(_sg._zoom.transform, tr);
}

export function _disconnectGraphResize() {
    if (_sg._resizeObserver) {
        _sg._resizeObserver.disconnect();
        _sg._resizeObserver = null;
    }
    if (_sg._resizeTimer !== null) {
        clearTimeout(_sg._resizeTimer);
        _sg._resizeTimer = null;
    }
}

export function _observeGraphResize() {
    _disconnectGraphResize();
    var container = _container();
    if (!container || typeof ResizeObserver === 'undefined') return;
    _sg._resizeObserver = new ResizeObserver(function() {
        if (_sg._resizeTimer !== null) clearTimeout(_sg._resizeTimer);
        _sg._resizeTimer = window.setTimeout(function() {
            _sg._resizeTimer = null;
            if (!_sg._data || !_sg._svg) return;
            var c = _container();
            if (!c || !c.clientWidth || !c.clientHeight) return;
            _render(_sg._data);
            _updateStats(_sg._data);
            _renderLegend(_sg._data);
        }, 160);
    });
    _sg._resizeObserver.observe(container);
}

export function _bindEdgeInteraction(selection: SemanticGraphSelection) {
    selection
        .on('mouseenter', function(evt: MouseEvent, d: SemanticGraphEdge) {
            if (_sg._hoverNode) return;
            _showEdgeTooltip(d, evt);
        })
        .on('mousemove', function(evt: MouseEvent) { _positionTooltip(evt); })
        .on('mouseleave', function() {
            if (!_sg._hoverNode) _hideTooltip();
        })
        .on('click', function(evt: MouseEvent, d: SemanticGraphEdge) {
            evt.stopPropagation();
            if (d.pending) _showPendingForEdge(d);
        });
}

export function _applyFocus() {
    if (!_sg._svg || !_sg._nodeEls || !_sg._linkEls) return;
    var path = _sg._pathHighlight;
    var focusId = _sg._hoverNode ? _sg._hoverNode.id : (_sg._selectedNode ? _sg._selectedNode.id : '');
    var focusSet: Set<string> | null = null;
    var focusLabels: Set<string> | null = null;
    if (!path && focusId) {
        focusSet = _neighborIdSet(focusId);
        focusLabels = computeFocusLabelSet(_sg._renderNodes, focusSet, focusId);
    }

    _sg._nodeEls.style('opacity', function(d: SemanticGraphNode) {
        if (path) return path.nodeIds[d.id] ? 1 : 0.14;
        if (focusSet) return focusSet.has(d.id) ? 1 : 0.13;
        return 1;
    });
    _sg._nodeEls.select('.node-ring')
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
    _sg._nodeEls.select('text.node-label').style('display', function(d: SemanticGraphNode) {
        if (path) return path.nodeIds[d.id] ? '' : 'none';
        if (focusLabels) return focusLabels.has(d.id) ? '' : 'none';
        return (_sg._layoutConfig.labelMode !== 'none' && d._autoLabel) ? '' : 'none';
    });

    _sg._linkEls.each(function(this: unknown, d: SemanticGraphEdge) {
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
    if (_sg._edgeHitEls) _sg._edgeHitEls.attr('d', semanticEdgePath);
}

export function _pathHint(text?: string) {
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

export function _edgeOnPath(edge: SemanticGraphEdge, hops: SemanticGraphPathHop[]) {
    var s = typeof edge.source === 'object' && edge.source ? edge.source.object_id : undefined;
    var t = typeof edge.target === 'object' && edge.target ? edge.target.object_id : undefined;
    return hops.some(function(h: SemanticGraphPathHop) {
        return (s === h.source && t === h.target) || (s === h.target && t === h.source);
    });
}

export function _clearPathHighlight() {
    _sg._pathHighlight = null;
    _applyFocus();
}

export function _highlightPath(nodes: SemanticGraphNode[], hops: SemanticGraphPathHop[]) {
    var ids: Record<string, boolean> = {};
    var byObject: Record<string, string> = {};
    (_sg._renderNodes || []).forEach(function(n: SemanticGraphNode) {
        if (n.object_id) byObject[n.object_id] = n.id;
    });
    nodes.forEach(function(n: SemanticGraphNode) { ids[byObject[n.id] || n.id] = true; });
    _sg._pathHighlight = { nodeIds: ids, hops: hops || [] };
    _applyFocus();
}

export function _pickPathNode(d: SemanticGraphNode) {
    if (!_sg._pathStart) {
        _sg._pathStart = d;
        _sg._pathHighlight = null;
        _sg._selectedNode = d;
        _applyFocus();
        _pathHint(t('graph.semantic.pathEnd'));
        return;
    }
    if (d.id === _sg._pathStart.id) return;
    _requestPath(_sg._pathStart, d);
}

export function _requestPath(start: SemanticGraphNode, end: SemanticGraphNode) {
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
                _sg._pathStart = null;
                return;
            }
            _highlightPath(result.path.nodes || [], result.path.edges || []);
            _pathHint(t('graph.semantic.pathHops', { count: result.path.length }));
            _sg._pathStart = null;
        })
        .catch(function(err: Error) {
            _pathHint('加载失败: ' + (err && err.message ? err.message : String(err)));
        });
}

export function _setPathMode(active: boolean) {
    _sg._pathMode = !!active;
    _sg._pathStart = null;
    var btn = document.getElementById('semantic-graph-path-btn');
    if (btn) btn.classList.toggle('active', _sg._pathMode);
    _clearPathHighlight();
    _pathHint(_sg._pathMode ? t('graph.semantic.pathStart') : '');
}

export function togglePathMode() {
    _setPathMode(!_sg._pathMode);
}

export function _onNodeClick(d: SemanticGraphNode) {
    if (_sg._pathMode) {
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

export function zoomBy(factor: number) {
    if (!_sg._svg || !_sg._zoom) return;
    _sg._svg.transition().duration(150).call(_sg._zoom.scaleBy, factor);
}

export function zoomReset() {
    _fitView(true);
}
