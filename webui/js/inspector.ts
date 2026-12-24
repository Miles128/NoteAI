/**
 * Inspector Module (右侧多 Tab 检查器)
 *
 * 对标 Tolaria 的 Right Inspector 面板，三个 Tab：
 * 1. AI - 知识库问答 / CLI Agent（同一面板内切换对话模式）
 * 2. Properties - 当前笔记的 frontmatter 属性
 * 3. Relations - 反向链接 + 语义关联（实体/概念/相关）
 */
(function() {
    'use strict';

    var _currentTab = 'ai';
    var _currentFilePath: string | null = null;

    /** 「语义」Tab 的对象条目（get_note_semantic_context 的 entities / concepts 元素） */
    interface SemanticContextObject {
        id: string;
        canonical_name?: string;
        statement?: string;
    }

    /** 「关系」栏中的语义关系条目（两端均可能为实体或概念） */
    interface SemanticContextRelation {
        source_id: string;
        source_name: string;
        source_kind?: string;
        target_id: string;
        target_name: string;
        target_kind?: string;
        relation_type: string;
        relation_label?: string;
    }

    const _escapeHtml = window.escapeHtml;

    /**
     * 切换 Tab
     */
    function switchTab(tabName: string) {
        _currentTab = tabName;

        var tabs = document.querySelectorAll('.inspector-tab');
        tabs.forEach(function(tab) {
            if (tab.getAttribute('data-inspector-tab') === tabName) {
                tab.classList.add('is-active');
            } else {
                tab.classList.remove('is-active');
            }
        });

        var contents = document.querySelectorAll('.inspector-tab-content');
        contents.forEach(function(content) {
            var contentTab = content.id.replace('inspector-content-', '');
            if (contentTab === tabName) {
                content.classList.add('is-active');
            } else {
                content.classList.remove('is-active');
            }
        });

        // 切换到非 AI Tab 时刷新数据
        if (tabName === 'properties' && _currentFilePath) {
            loadProperties(_currentFilePath);
        } else if (tabName === 'relations' && _currentFilePath) {
            loadBacklinks(_currentFilePath);
            loadSemantic(_currentFilePath);
        }
    }

    /**
     * 切换对话模式（知识库问答 / CLI Agent）
     */
    function setChatMode(mode: string) {
        var aiBlock = document.getElementById('inspector-chat-ai');
        var cliBlock = document.getElementById('inspector-chat-cli');
        if (aiBlock) aiBlock.classList.toggle('is-active', mode !== 'cli');
        if (cliBlock) cliBlock.classList.toggle('is-active', mode === 'cli');
        document.querySelectorAll('.inspector-chat-switch-btn').forEach(function(btn) {
            btn.classList.toggle('is-active', btn.getAttribute('data-chat-mode') === mode);
        });
        if (mode === 'cli') {
            const cliAgentModule = window.CliAgentModule;
            if (window.ensureMarkedConfigured) {
                window.ensureMarkedConfigured().catch(function() { /* ignore */ });
            }
            if (cliAgentModule && cliAgentModule.loadAgents) {
                cliAgentModule.loadAgents().then(function() {
                    if (cliAgentModule && cliAgentModule.renderAgentSelector) {
                        cliAgentModule.renderAgentSelector();
                    }
                });
            }
        }
    }


    /**
     * 解析 frontmatter
     */
    function _parseFrontmatter(text: string) {
        var meta: Record<string, unknown> = {};
        var body = String(text || '');
        var match = body.match(/^\s*---[ \t]*\r?\n([\s\S]*?)\r?\n---[ \t]*\r?\n?/);
        if (!match) return { meta: meta, body: body };

        var yaml = match[1];
        body = body.substring(match[0].length);

        yaml.split(/\r?\n/).forEach(function(line: string) {
            var m = line.match(/^([a-zA-Z_][a-zA-Z0-9_-]*)\s*:\s*(.*)$/);
            if (!m) return;
            var key = m[1];
            var val: string | string[] = m[2].trim();
            // 去掉引号
            if ((val.startsWith('"') && val.endsWith('"')) ||
                (val.startsWith("'") && val.endsWith("'"))) {
                val = val.slice(1, -1);
            }
            // 数组格式 [a, b, c]
            if (val.startsWith('[') && val.endsWith(']')) {
                val = val.slice(1, -1).split(',').map(function(s: string) { return s.trim(); }).filter(Boolean);
            }
            meta[key] = val;
        });

        return { meta: meta, body: body };
    }

    /**
     * 加载属性 Tab
     */
    function loadProperties(filePath: string | null) {
        const body = document.getElementById('inspector-properties-body');
        if (!body) return;

        if (!filePath) {
            body.innerHTML = '<div class="inspector-empty">' +
                (window.t ? window.t('inspector.propertiesEmpty') : '选择一篇笔记查看属性') + '</div>';
            return;
        }

        body.innerHTML = '<div class="inspector-empty">' +
            (window.t ? window.t('inspector.loading') : '加载中…') + '</div>';

        if (!window.api || !window.api.readFileRaw) {
            body.innerHTML = '<div class="inspector-empty">API 不可用</div>';
            return;
        }

        (window.cachedReadFileRaw || window.api.readFileRaw)(filePath).then(function(result) {
            if (!result || !result.success) {
                throw new Error((result && result.message) || '读取失败');
            }

            var rawContent = result.content || '';
            var text = '';
            try {
                text = window.b64DecodeUtf8(rawContent);
            } catch (e) {
                text = rawContent;
            }

            var parsed = _parseFrontmatter(text);
            var meta = parsed.meta;
            var html = '';

            // 基本信息
            html += '<div class="inspector-prop-section">';
            html += '<div class="inspector-prop-section-title">' +
                (window.t ? window.t('inspector.basicInfo') : '基本信息') + '</div>';
            var fileName = filePath.split('/').pop() || filePath;
            html += _renderPropRow('文件名', _escapeHtml(fileName));
            html += _renderPropRow('路径', '<span style="word-break:break-all">' + _escapeHtml(filePath) + '</span>');
            html += '</div>';

            // Frontmatter 属性（tags 行提供轻量编辑，其余键保持只读展示）
            var metaKeys = Object.keys(meta).filter(function(k) { return k !== 'tags'; });
            html += '<div class="inspector-prop-section">';
            html += '<div class="inspector-prop-section-title">' +
                (window.t ? window.t('inspector.frontmatter') : 'Frontmatter') + '</div>';
            html += '<div id="inspector-tag-edit-slot"></div>';
            metaKeys.forEach(function(key) {
                var val = meta[key];
                html += _renderPropRow(_escapeHtml(key), _formatPropValue(key, val));
            });
            html += '</div>';

            // 统计信息
            var bodyText = parsed.body;
            var charCount = bodyText.length;
            var wordCount = bodyText.replace(/\s+/g, ' ').trim().split(' ').length;
            var lineCount = bodyText.split(/\r?\n/).length;
            html += '<div class="inspector-prop-section">';
            html += '<div class="inspector-prop-section-title">' +
                (window.t ? window.t('inspector.stats') : '统计') + '</div>';
            html += _renderPropRow('字符数', String(charCount));
            html += _renderPropRow('词数', String(wordCount));
            html += _renderPropRow('行数', String(lineCount));
            html += '</div>';

            body.innerHTML = html;
            var rawTags = meta.tags;
            var initialTagText = Array.isArray(rawTags)
                ? rawTags.map(function(t) { return String(t); }).join(', ')
                : String(rawTags || '');
            _mountTagEditor(body, filePath || '', initialTagText);
        }).catch(function(err) {
            body.innerHTML = '<div class="inspector-empty">' +
                (window.t ? window.t('inspector.loadFailed') : '加载失败') + ': ' + _escapeHtml(err.message || '') + '</div>';
        });
    }

    function _mountTagEditor(bodyEl: HTMLElement, filePath: string, initialText: string) {
        var slot = bodyEl.querySelector('#inspector-tag-edit-slot') as HTMLElement | null;
        if (!slot || !filePath) return;
        var row = document.createElement('div');
        row.className = 'inspector-prop-row inspector-tag-edit-row';
        var keyEl = document.createElement('span');
        keyEl.className = 'inspector-prop-key';
        keyEl.textContent = 'tags';
        row.appendChild(keyEl);

        var box = document.createElement('div');
        box.className = 'inspector-tag-edit-controls';
        box.style.cssText = 'flex:1;min-width:0;display:flex;flex-direction:column;gap:4px;';

        var input = document.createElement('input');
        input.type = 'text';
        input.className = 'inspector-tag-edit-input form-input';
        input.value = initialText;
        input.placeholder = window.t ? window.t('inspector.tagEditPlaceholder') : '逗号分隔多个标签';
        input.style.fontSize = '12px';
        box.appendChild(input);

        var btnLine = document.createElement('div');
        btnLine.style.cssText = 'display:flex;align-items:center;gap:8px;';
        var saveBtn = document.createElement('button');
        saveBtn.type = 'button';
        saveBtn.className = 'inspector-tag-save-btn btn btn-sm';
        saveBtn.textContent = (window.t ? window.t('inspector.tagSaveBtn') : '保存') || '保存';
        var statusEl = document.createElement('span');
        statusEl.className = 'inspector-tag-edit-status settings-hint';
        btnLine.appendChild(saveBtn);
        btnLine.appendChild(statusEl);
        box.appendChild(btnLine);
        row.appendChild(box);
        slot.appendChild(row);

        saveBtn.addEventListener('click', async function() {
            var list = input.value.split(/[,，、]/).map(function(s) { return s.trim(); }).filter(Boolean);
            saveBtn.disabled = true;
            try {
                var res = await window.api.saveFileContent(filePath, '', { frontmatter_patch: { tags: list } });
                if (res && res.success) {
                    statusEl.textContent = (window.t ? window.t('inspector.tagSaved') : '已保存') || '已保存';
                    loadProperties(filePath);
                } else {
                    statusEl.textContent = (res && res.message) || '保存失败';
                }
            } catch (err) {
                statusEl.textContent = (err as Error).message || '保存失败';
            } finally {
                saveBtn.disabled = false;
            }
        });
    }

    function _renderPropRow(key: string, valueHtml: string) {
        return '<div class="inspector-prop-row">' +
            '<span class="inspector-prop-key">' + key + '</span>' +
            '<span class="inspector-prop-value">' + valueHtml + '</span>' +
            '</div>';
    }

    function _formatPropValue(key: string, val: unknown) {
        if (Array.isArray(val)) {
            return val.map(function(v) {
                return '<span class="inspector-prop-chip">' + _escapeHtml(v) + '</span>';
            }).join('');
        }
        var str = String(val);
        // topic 字段特殊渲染
        if (key === 'topic' || key === '主题') {
            var parts = str.split('>').map(function(s) { return s.trim(); }).filter(Boolean);
            return parts.map(function(p, i) {
                return '<span class="inspector-prop-chip' + (i === 0 ? ' primary' : '') + '">' + _escapeHtml(p) + '</span>';
            }).join('');
        }
        // tags 字段
        if (key === 'tags' || key === '标签') {
            var tags = str.split(',').map(function(s) { return s.trim(); }).filter(Boolean);
            return tags.map(function(t) {
                return '<span class="inspector-prop-chip">#' + _escapeHtml(t) + '</span>';
            }).join('');
        }
        // URL 字段：仅允许 http/https 协议（防 javascript: 等注入）
        if (key === 'url' || key === 'source' || key === '链接') {
            if (/^https?:\/\//i.test(str)) {
                var safeHref = window.safeUrl ? window.safeUrl(str) : str;
                return '<a href="' + _escapeHtml(safeHref) + '" target="_blank" rel="noopener">' + _escapeHtml(str) + '</a>';
            }
        }
        // 日期字段
        if (key === 'date' || key === 'created' || key === 'updated' || key === '日期') {
            return '<span style="font-variant-numeric:tabular-nums">' + _escapeHtml(str) + '</span>';
        }
        return _escapeHtml(str);
    }

    /**
     * 加载 Semantic Tab：当前笔记的语义参数（实体/概念/相关）
     */
    function loadSemantic(filePath: string | null) {
        const body = document.getElementById('inspector-semantic-body');
        if (!body) return;

        if (!filePath || !/\.md$/i.test(filePath || '')) {
            body.innerHTML = '<div class="inspector-empty">' +
                (window.t ? window.t('inspector.semanticEmpty') : '选择一篇笔记查看语义参数') + '</div>';
            return;
        }

        body.innerHTML = '<div class="inspector-empty">' +
            (window.t ? window.t('inspector.loading') : '加载中…') + '</div>';

        if (!window.api || !window.api.getNoteSemanticContext) {
            body.innerHTML = '<div class="inspector-empty">API 不可用</div>';
            return;
        }

        window.api.getNoteSemanticContext(filePath).then(function(data) {
            if (!data || !data.success) {
                body.innerHTML = '<div class="inspector-empty">' +
                    (window.t ? window.t('inspector.semanticEmpty') : '选择一篇笔记查看语义参数') + '</div>';
                return;
            }

            var group = function(title: string, items: SemanticContextObject[] | undefined, kind: string) {
                if (!items || !items.length) return '';
                return '<div class="inspector-semantic-group"><div class="inspector-semantic-title">' + _escapeHtml(title) + '</div><div class="inspector-semantic-items">' + items.map(function(item: SemanticContextObject) {
                    var label = item.canonical_name || item.statement || '';
                    return '<button class="inspector-semantic-chip" data-semantic-kind="' + kind + '" data-semantic-id="' + _escapeHtml(item.id) + '">' + _escapeHtml(label) + '</button>';
                }).join('') + '</div></div>';
            };

            var relations = (data.relations || []).map(function(relation: SemanticContextRelation) {
                var sourceKind = relation.source_kind === 'concept' ? 'concept' : 'entity';
                var targetKind = relation.target_kind === 'entity' ? 'entity' : 'concept';
                var relationLabel = relation.relation_label || relation.relation_type;
                return '<span class="inspector-semantic-relation"><button class="inspector-semantic-chip" data-semantic-kind="' + sourceKind + '" data-semantic-id="' + _escapeHtml(relation.source_id) + '">' + _escapeHtml(relation.source_name) + '</button><em>' + _escapeHtml(relationLabel) + '</em><button class="inspector-semantic-chip" data-semantic-kind="' + targetKind + '" data-semantic-id="' + _escapeHtml(relation.target_id) + '">' + _escapeHtml(relation.target_name) + '</button></span>';
            }).join('');

            var html = group(window.t ? window.t('semantic.tabs.entities') : '实体', data.entities, 'entity') +
                group(window.t ? window.t('semantic.tabs.concepts') : '概念', data.concepts, 'concept') +
                (relations ? '<div class="inspector-semantic-group"><div class="inspector-semantic-title">' + _escapeHtml(window.t ? window.t('semantic.related') : '相关') + '</div><div class="inspector-semantic-items">' + relations + '</div></div>' : '');

            body.innerHTML = html || '<div class="inspector-empty">' +
                (window.t ? window.t('inspector.semanticEmpty') : '选择一篇笔记查看语义参数') + '</div>';

            body.onclick = function(event: MouseEvent) {
                var button = (event.target as Element).closest('[data-semantic-kind][data-semantic-id]') as HTMLElement | null;
                if (!button || !window.SemanticWorkbenchModule || !window.SemanticWorkbenchModule.openObject) return;
                var kind = button.dataset.semanticKind;
                if (kind === 'entity' || kind === 'concept') window.SemanticWorkbenchModule.openObject(kind, button.dataset.semanticId as string);
            };
        }).catch(function() {
            body.innerHTML = '<div class="inspector-empty">' +
                (window.t ? window.t('inspector.loadFailed') : '加载失败') + '</div>';
        });
    }

    /**
     * 加载 Backlinks Tab
     */
    function loadBacklinks(filePath: string | null) {
        const body = document.getElementById('inspector-backlinks-body');
        if (!body) return;

        if (!filePath) {
            body.innerHTML = '<div class="inspector-empty">' +
                (window.t ? window.t('inspector.backlinksEmpty') : '选择一篇笔记查看反向链接') + '</div>';
            return;
        }

        body.innerHTML = '<div class="inspector-empty">' +
            (window.t ? window.t('inspector.loading') : '加载中…') + '</div>';

        if (!window.api || !window.api.getBacklinks) {
            body.innerHTML = '<div class="inspector-empty">API 不可用</div>';
            return;
        }

        window.api.getBacklinks(filePath).then(function(result) {
            if (!result || !result.success) {
                body.innerHTML = '<div class="inspector-empty">' +
                    (window.t ? window.t('inspector.backlinksEmpty') : '暂无反向链接') + '</div>';
                return;
            }

            var backlinks = result.backlinks || result.links || [];
            if (!Array.isArray(backlinks) || backlinks.length === 0) {
                body.innerHTML = '<div class="inspector-empty">' +
                    (window.t ? window.t('inspector.backlinksEmpty') : '暂无反向链接') + '</div>';
                return;
            }

            var html = backlinks.map(function(link) {
                var fromPath = link.from || link.from_path || link.path || '';
                var fromName = link.from_name || link.name || (fromPath ? fromPath.split('/').pop() : '');
                var snippet = link.snippet || link.context || '';
                var topic = link.topic || '';
                return '<div class="backlink-item" data-path="' + _escapeHtml(fromPath) + '" data-name="' + _escapeHtml(fromName) + '">' +
                    '<div class="backlink-item-title">' + _escapeHtml(fromName) + '</div>' +
                    (snippet ? '<div class="backlink-item-snippet">' + _escapeHtml(snippet) + '</div>' : '') +
                    (topic ? '<div class="backlink-item-topic">' + _escapeHtml(topic) + '</div>' : '') +
                    '</div>';
            }).join('');

            body.innerHTML = html;

            var items = body.querySelectorAll('.backlink-item');
            items.forEach(function(item) {
                item.addEventListener('click', function() {
                    var path = item.getAttribute('data-path');
                    var name = item.getAttribute('data-name');
                    if (path && window.TreeModule && window.TreeModule.selectFile) {
                        window.TreeModule.selectFile(path, name || undefined);
                    }
                });
            });
        }).catch(function(err) {
            body.innerHTML = '<div class="inspector-empty">' +
                (window.t ? window.t('inspector.loadFailed') : '加载失败') + ': ' + _escapeHtml(err.message || '') + '</div>';
        });
    }

    /**
     * 当选中文件变化时调用
     */
    function onFileSelected(filePath: string | null) {
        _currentFilePath = filePath;
        if (_currentTab === 'properties' && filePath) {
            loadProperties(filePath);
        } else if (_currentTab === 'relations' && filePath) {
            loadBacklinks(filePath);
            loadSemantic(filePath);
        }
    }

    function init() {
        var tabs = document.querySelectorAll('.inspector-tab');
        tabs.forEach(function(tab) {
            tab.addEventListener('click', function() {
                var tabName = tab.getAttribute('data-inspector-tab');
                if (tabName) switchTab(tabName);
            });
        });

        document.querySelectorAll('.inspector-chat-switch-btn').forEach(function(btn) {
            btn.addEventListener('click', function() {
                setChatMode(btn.getAttribute('data-chat-mode') || 'ai');
            });
        });
        if (window.AIGate) window.AIGate.apply(window.uiConfig);
    }

    window.InspectorModule = {
        switchTab: switchTab,
        onFileSelected: onFileSelected,
        loadProperties: loadProperties,
        loadBacklinks: loadBacklinks,
        loadSemantic: loadSemantic,
        setChatMode: setChatMode,
        init: init,
        getCurrentTab: function() { return _currentTab; }
    };

    // init() 由 main.mjs 在 import 本模块时显式调用，不再监听 DOMContentLoaded
})();
