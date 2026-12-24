// ============================================================================
// semantic-graph-toolbar.ts —— 语义星云图工具栏与面板（I2 K2 拆分）
// 职责：scope/关系类型筛选与图例筛选面板、布局控件同步、导出 SVG/PNG、待确认关系面板。
// 状态：统一读写 renderer 导出的共享状态袋 _sg，跨模块渲染/交互调用经 ES import。
// ============================================================================
import { _FALLBACK_DIMENSION, _dimensionColor, _highlight, _render, _renderLegend, _sg, _svgSize, _themeBgColor, _updateStats } from './semantic-graph-renderer';
import { load, refresh, t } from './semantic-graph';
import { _applyFocus, _findNodeByObject, _fitView, _hideNeighbors, _setPathMode, _showNeighbors, _zoomToNode } from './semantic-graph-interactions';
import type { SemanticGraphData, SemanticGraphEdge, SemanticGraphExportResult, SemanticGraphNode, SemanticMutationResult, SemanticPendingRelation, SemanticRelationType } from './semantic-graph-renderer';
import { SemanticLayoutMode, SemanticLabelMode, saveSemanticLayoutConfig, computeAutoLabels, setSemanticNodeScale } from './semantic-graph-layout';

export function _typeLabel(item: SemanticRelationType | null | undefined) {
    if (!item) return '';
    var key = 'graph.relation.' + item.code;
    var label = t(key);
    return label === key ? (item.label || item.code) : label;
}

export function _setRelationTypes(types: SemanticRelationType[]) {
    _sg._state.relationTypes = types && types.length ? types : null;
    _sg._typeMap = {};
    (types || []).forEach(function(item: SemanticRelationType) { _sg._typeMap[item.code] = item; });
}

export function _mergeObservedTypes(data: SemanticGraphData | null) {
    if (!_sg._state.relationTypes) return;
    (data && data.edges ? data.edges : []).forEach(function(e: SemanticGraphEdge) {
        var code = e.relation_type;
        if (!code || _sg._typeMap[code]) return;
        var pseudo = { code: code, label: code, dimension: _FALLBACK_DIMENSION, pending: !!e.pending };
        _sg._typeMap[code] = pseudo;
        _sg._state.relationTypes!.push(pseudo);
    });
}

export function _loadRelationTypes() {
    if (_sg._state.relationTypes && _sg._state.relationTypes.length) return Promise.resolve(_sg._state.relationTypes);
    if (!window.api || !window.api.getSemanticRelationTypes) return Promise.resolve([]);
    return window.api.getSemanticRelationTypes().then(function(res: { success?: boolean; types?: SemanticRelationType[] }) {
        var types = (res && res.success && res.types) || [];
        _setRelationTypes(types);
        return types;
    }).catch(function() { return []; });
}

export function _relationTypes(): SemanticRelationType[] {
    if (_sg._state.relationTypes && _sg._state.relationTypes.length) return _sg._state.relationTypes;
    // RPC 未就绪时的兜底：从当前数据里出现的边类型推导。
    var seen: Record<string, SemanticRelationType> = {};
    ((_sg._data && _sg._data.edges) || []).forEach(function(e: SemanticGraphEdge) {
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

export function _hasHiddenTypes() {
    return Object.keys(_sg._state.hiddenTypes).some(function(k) { return _sg._state.hiddenTypes[k]; });
}

export function _visibleGraph(data: SemanticGraphData | null) {
    var links = ((data && data.edges) || []).filter(function(e: SemanticGraphEdge) {
        return !_sg._state.hiddenTypes[e.relation_type];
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

export function _pendingPanel() {
    return document.getElementById('semantic-pending-panel');
}

export function _pendingListEl() {
    return document.getElementById('semantic-pending-list') as HTMLElement | null;
}

export function _renderPendingItems(list: HTMLElement, items: SemanticPendingRelation[]) {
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
        type.textContent = _typeLabel(_sg._typeMap[item.relation_type] || { code: item.relation_type })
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

export function _highlightPendingItems() {
    var list = _pendingListEl();
    if (!list || !_sg._pendingFocusIds.length) return;
    var ids = _sg._pendingFocusIds;
    _sg._pendingFocusIds = [];
    list.querySelectorAll<HTMLElement>('.semantic-pending-item').forEach(function(el) {
        var relationId = el.dataset.relationId;
        if (!relationId || ids.indexOf(relationId) < 0) return;
        el.classList.add('focus');
        if (el.scrollIntoView) el.scrollIntoView({ block: 'nearest' });
    });
}

export function refreshPendingList() {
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

export function _updateRelation(relationId: string | undefined, status: string) {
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

export function togglePendingPanel(force?: boolean) {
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

export function _bindPendingPanel() {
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

export function _showPendingForEdge(edge: SemanticGraphEdge) {
    _sg._pendingFocusIds = edge.pending_ids || [];
    togglePendingPanel(true);
}

export function _updateLayoutLabel() {
    var btn = document.getElementById('semantic-graph-layout-btn');
    if (!btn) return;
    var label = btn.querySelector('span') || btn;
    label.textContent = t('graph.semantic.layout.' + _sg._state.layout);
    btn.classList.toggle('active', _sg._state.layout !== 'force');
}

export function cycleLayout() {
    var order: SemanticLayoutMode[] = ['force', 'hierarchy', 'cluster', 'category'];
    var index = order.indexOf(_sg._state.layout);
    _sg._state.layout = order[(index + 1) % order.length];
    _updateLayoutLabel();
    if (!_sg._data) return;
    _render(_sg._data);
    _updateStats(_sg._data);
    _renderLegend(_sg._data);
    if (_sg._selectedNode) {
        var still = _findNodeByObject(_sg._selectedNode.object_id);
        if (still) _highlight(still);
    }
}

export function _serializeSvg() {
    if (!_sg._svg) return '';
    var source = _sg._svg.node() as SVGSVGElement;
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

export function _saveExport(content: string, format: string) {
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

export function exportSvg() {
    _saveExport(_serializeSvg(), 'svg');
}

export function exportPng() {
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

export function _syncSemanticControls() {
    var densityEl = document.getElementById('semantic-graph-density') as HTMLInputElement | null;
    var densityVal = document.getElementById('semantic-graph-density-val');
    var nodeSizeEl = document.getElementById('semantic-graph-node-size') as HTMLInputElement | null;
    var nodeSizeVal = document.getElementById('semantic-graph-node-size-val');
    var labelEl = document.getElementById('semantic-graph-labels') as HTMLSelectElement | null;
    if (densityEl) densityEl.value = String(_sg._layoutConfig.density);
    if (densityVal) densityVal.textContent = String(_sg._layoutConfig.density) + '%';
    if (nodeSizeEl) nodeSizeEl.value = String(Math.round(_sg._layoutConfig.nodeScale * 100));
    if (nodeSizeVal) nodeSizeVal.textContent = Math.round(_sg._layoutConfig.nodeScale * 100) + '%';
    if (labelEl) labelEl.value = _sg._layoutConfig.labelMode;
    setSemanticNodeScale(_sg._layoutConfig.nodeScale);
    _updateLayoutLabel();
}

export function _isInsideEl(target: EventTarget | null, selector: string) {
    return !!(target && target instanceof Element && target.closest(selector));
}

export function toggleScopeFilter(force?: boolean) {
    var pop = document.getElementById('semantic-scope-popover');
    if (!pop) return;
    var open = typeof force === 'boolean' ? force : pop.hidden;
    pop.hidden = !open;
    if (open) {
        var menu = document.getElementById('semantic-export-menu');
        if (menu) menu.hidden = true;
    }
}

export function toggleExportMenu(force?: boolean) {
    var menu = document.getElementById('semantic-export-menu');
    if (!menu) return;
    var open = typeof force === 'boolean' ? force : menu.hidden;
    menu.hidden = !open;
    if (open) {
        var pop = document.getElementById('semantic-scope-popover');
        if (pop) pop.hidden = true;
    }
}

export function _bindSemanticControls() {
    var controls = document.getElementById('graph-semantic-controls');
    if (!controls || controls.dataset.semanticBound === '1') return;
    controls.dataset.semanticBound = '1';
    var densityEl = document.getElementById('semantic-graph-density') as HTMLInputElement | null;
    var densityVal = document.getElementById('semantic-graph-density-val');
    if (densityEl) {
        var densityInput = densityEl;
        densityInput.value = String(_sg._layoutConfig.density);
        densityInput.addEventListener('input', function() {
            var v = parseInt(densityInput.value, 10);
            if (!Number.isFinite(v)) v = 78;
            _sg._layoutConfig.density = Math.max(20, Math.min(100, v));
            if (densityVal) densityVal.textContent = String(_sg._layoutConfig.density) + '%';
            if (_sg._densityTimer !== null) {
                clearTimeout(_sg._densityTimer);
                _sg._densityTimer = null;
            }
            _sg._densityTimer = window.setTimeout(function() {
                _sg._densityTimer = null;
                saveSemanticLayoutConfig(_sg._layoutConfig);
                if (_sg._data && _sg._svg) {
                    _render(_sg._data);
                    _updateStats(_sg._data);
                    _renderLegend(_sg._data);
                }
            }, 70);
        });
    }
    var nodeSizeEl = document.getElementById('semantic-graph-node-size') as HTMLInputElement | null;
    var nodeSizeVal = document.getElementById('semantic-graph-node-size-val');
    if (nodeSizeEl) {
        var nodeSizeInput = nodeSizeEl;
        nodeSizeInput.value = String(Math.round(_sg._layoutConfig.nodeScale * 100));
        nodeSizeInput.addEventListener('input', function() {
            var v = parseInt(nodeSizeInput.value, 10);
            if (!Number.isFinite(v)) v = 100;
            var percent = Math.max(50, Math.min(180, v));
            _sg._layoutConfig.nodeScale = percent / 100;
            if (nodeSizeVal) nodeSizeVal.textContent = percent + '%';
            if (_sg._nodeSizeTimer !== null) {
                clearTimeout(_sg._nodeSizeTimer);
                _sg._nodeSizeTimer = null;
            }
            _sg._nodeSizeTimer = window.setTimeout(function() {
                _sg._nodeSizeTimer = null;
                setSemanticNodeScale(_sg._layoutConfig.nodeScale);
                saveSemanticLayoutConfig(_sg._layoutConfig);
                if (_sg._data && _sg._svg) {
                    _render(_sg._data);
                    _updateStats(_sg._data);
                    _renderLegend(_sg._data);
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
            _sg._layoutConfig.labelMode = v as SemanticLabelMode;
            saveSemanticLayoutConfig(_sg._layoutConfig);
            computeAutoLabels(_sg._renderNodes, _sg._layoutConfig.labelMode);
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
            for (var si = 0; si < _sg._renderNodes.length; si++) {
                if (String(_sg._renderNodes[si].name || '').toLowerCase().indexOf(q) >= 0) {
                    found = _sg._renderNodes[si];
                    break;
                }
            }
            if (!found) {
                if (window.ToastModule && window.ToastModule.error) {
                    window.ToastModule.error(t('graph.semantic.searchNoResult', { query: raw }));
                }
                return;
            }
            if (_sg._pathMode) _setPathMode(false);
            _sg._selectedNode = found;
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

export function _renderFilterPanel() {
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
        var hidden = !!_sg._state.hiddenTypes[item.code];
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

export function _applyFilter() {
    _renderFilterPanel();
    if (!_sg._data) return;
    _render(_sg._data);
    _updateStats(_sg._data);
    _renderLegend(_sg._data);
    if (_sg._selectedNode) {
        var still = _findNodeByObject(_sg._selectedNode.object_id);
        if (still) _highlight(still);
        else _hideNeighbors();
    }
}

export function _setTypeVisible(code: string, visible: boolean) {
    if (visible) delete _sg._state.hiddenTypes[code];
    else _sg._state.hiddenTypes[code] = true;
    _applyFilter();
}

export function setAllTypes(visible: boolean) {
    _relationTypes().forEach(function(item: SemanticRelationType) {
        if (visible) delete _sg._state.hiddenTypes[item.code];
        else _sg._state.hiddenTypes[item.code] = true;
    });
    _applyFilter();
}

export function toggleRelationFilter(force?: boolean) {
    var panel = document.getElementById('semantic-relation-filter');
    if (!panel) return;
    var open = typeof force === 'boolean' ? force : panel.style.display === 'none';
    if (open) _renderFilterPanel();
    panel.style.display = open ? 'block' : 'none';
    var btn = document.getElementById('semantic-graph-relation-btn');
    if (btn) btn.classList.toggle('active', open);
}
