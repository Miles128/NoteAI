import {
    citationOriginKind,
    citationRefClassName,
    citationKindBadgeClass,
    citationBadgeKey,
    citationOriginLabelKey,
    groupCitationsByOrigin,
    shouldShowCitationGroupHeaders,
    shouldLinkifyCitationNode
} from './citation-display';

(function() { 'use strict';

window.AssistantModule = (function() {
    /** 面板打开前后侧栏宽度的还原快照 */
    interface AiLayoutSnapshot {
        prevSidebarWidthStyle?: string;
        didShrinkSidebar?: boolean;
    }

    interface AssistantContentState {
        raw: string;
        sourceMode: boolean;
        citations: RagCitation[];
        traceId?: string;
    }

    type AiContentElement = HTMLElement & { __aiChatState?: AssistantContentState | null };

    var _chatHistory: Array<{ role: string; content: string }> = [];
    var _lastSentPayload: { question: string; options: RagChatRequestOptions } | null = null;
    var _isStreaming = false;
    var _indexBuilt = false;
    var _panelVisible = false;
    /** 打开 AI 侧栏收窄等 {@link _thawAILayout} */
    var _aiLayoutSnap: AiLayoutSnapshot | null = null;
    var _AI_PANEL_DEFAULT_W = 380;
    /** 专注问答弹窗状态与侧栏宽度/高度快照 */
    var _focusMode = false;
    var _focusSnap: { width: string; height: string } | null = null;
    /** 顶部「对话」视图：整块右侧区域只显示对话（对标 Codex 页面模式） */
    var _pageMode = false;

    var _markdownReadyPromise: Promise<void> | null = null;

    function _ensureMarkdownReady(): Promise<void> {
        if (typeof window.marked !== 'undefined') return Promise.resolve();
        if (!window.ensureMarkedConfigured) return Promise.resolve();
        if (!_markdownReadyPromise) {
            _markdownReadyPromise = Promise.resolve(window.ensureMarkedConfigured()).then(function() {
                _refreshAssistantMarkdownPreviews();
            }).catch(function(err) {
                _markdownReadyPromise = null;
                console.warn('[Assistant] markdown libraries failed to load:', err);
            });
        }
        return _markdownReadyPromise;
    }

    function _refreshAssistantMarkdownPreviews(root?: ParentNode) {
        var scope = root || document;
        var els = scope.querySelectorAll('.ai-panel-messages .ai-msg.ai-assistant > .ai-msg-content.ai-msg-md');
        els.forEach(function(el) {
            var contentEl = el as HTMLElement;
            var state = (contentEl as AiContentElement).__aiChatState as AssistantContentState | undefined;
            if (state && !state.sourceMode) {
                state.raw = state.raw || '';
                _renderAssistantContent(contentEl, state);
            }
        });
    }

    /**
     * 打开前：侧栏若为展开则缩至约 75%；AI 列宽约等于让出的宽幅。#content-panel 不再写死宽度，避免溢出被裁剪。
     */
    function _freezeForAIPanel(panel: HTMLElement | null) {
        var sidebar = document.getElementById('sidebar');
        var snap: AiLayoutSnapshot = {};

        if (sidebar) snap.prevSidebarWidthStyle = sidebar.style.width || '';

        /* 不把 content-panel 设为 flex:0（会导致总宽超限 + right-area overflow:hidden 裁掉整列 AI）；
         * 仅靠侧栏收窄 + AI 弹性宽度，中间区主要由 flex 自然分配。 */

        if (!panel) {
            _aiLayoutSnap = snap;
            return;
        }

        if (!sidebar || sidebar.classList.contains('collapsed') || sidebar.offsetWidth < 40) {
            panel.style.width = _AI_PANEL_DEFAULT_W + 'px';
            _aiLayoutSnap = snap;
            return;
        }

        var sw = sidebar.offsetWidth;
        var newSw = Math.max(180, Math.round(sw * 0.75));
        var freed = Math.max(0, sw - newSw);

        sidebar.style.width = newSw + 'px';
        snap.didShrinkSidebar = true;
        var baseW = freed > 0 ? freed : Math.round(sw * 0.25);
        panel.style.width = Math.min(520, Math.max(320, baseW)) + 'px';

        _aiLayoutSnap = snap;
    }

    /** 关闭时还原侧栏与 AI 列内联宽度 */
    function _thawAILayout(panel: HTMLElement | null) {
        var snap = _aiLayoutSnap;
        _aiLayoutSnap = null;
        var sidebar = document.getElementById('sidebar');

        if (snap && snap.didShrinkSidebar && sidebar) {
            if (snap.prevSidebarWidthStyle) {
                sidebar.style.width = snap.prevSidebarWidthStyle;
            } else {
                sidebar.style.removeProperty('width');
            }
        }

        if (panel) panel.style.removeProperty('width');

    }

    function _setRightAreaAiOpen(open: boolean) {
        var ra = document.getElementById('right-area');
        if (!ra) return;
        if (open) ra.classList.add('ai-panel-open');
        else ra.classList.remove('ai-panel-open');
    }

    /** 切换整页对话布局：右侧区域让给 AI 面板，隐藏中间笔记列与正文 */
    function _setPageMode(on: boolean) {
        _pageMode = on;
        var panel = document.getElementById('ai-panel');
        var ra = document.getElementById('right-area');
        if (panel) panel.classList.toggle('ai-panel-page', on);
        if (ra) ra.classList.toggle('ai-panel-page', on);
        if (document.body) document.body.classList.toggle('ai-panel-page-open', on);
    }

    var _aiBindingsDone = false;
    var _resizersInstalled = false;

    function ensureAiBindings() {
        if (_aiBindingsDone) return true;

        var input = document.getElementById('ai-input');
        var sendBtn = document.getElementById('ai-send-btn');
        if (!input || !sendBtn) {
            console.warn('[Assistant] ai-input / ai-send-btn missing; will retry next open');
            return false;
        }

        input.addEventListener('keydown', function(e) {
            if (e.key !== 'Enter') return;
            if (e.shiftKey) return;
            e.preventDefault();
            sendMessage();
        });

        sendBtn.addEventListener('click', function() {
            sendMessage();
        });

        _ensureResizersInstalled();
        _ensureFocusBindings();
        _aiBindingsDone = true;
        return true;
    }

    function _ensureFocusBindings() {
        if (document.documentElement.dataset.aiFocusBound) return;
        document.documentElement.dataset.aiFocusBound = '1';

        document.addEventListener('keydown', function(e) {
            if (e.key === 'Escape' && _focusMode) {
                _setFocusMode(false);
                return;
            }
            if ((e.metaKey || e.ctrlKey) && e.shiftKey && (e.key === 'j' || e.key === 'J')) {
                if (window.AIGate && !window.AIGate.guard('chat')) return;
                e.preventDefault();
                toggleFocus();
            }
        });

    }

    function init() {
        ensureAiBindings();
        if (window.ChatHistoryModule && typeof window.ChatHistoryModule.refreshList === 'function') {
            window.ChatHistoryModule.refreshList();
        }
    }

    function _syncViewMode() {
        if (window.ViewMode && typeof window.ViewMode.sync === 'function') window.ViewMode.sync();
    }

    /** 进入 / 退出独立浮窗对话；复用同一个侧栏 DOM，会话与流式输出不中断 */
    function _setFocusMode(on: boolean) {
        var panel = document.getElementById('ai-panel');
        if (!panel) return;
        if (on && !_panelVisible) return;
        if (on && _pageMode) return;

        _focusMode = on;
        if (on) {
            if (window.InspectorModule) {
                if (typeof window.InspectorModule.switchTab === 'function') window.InspectorModule.switchTab('ai');
                if (typeof window.InspectorModule.setChatMode === 'function') window.InspectorModule.setChatMode('ai');
            }
            _focusSnap = {
                width: panel.style.width,
                height: panel.style.height
            };
            panel.style.removeProperty('width');
            panel.style.removeProperty('height');
            panel.classList.add('ai-panel-focus');
        } else {
            panel.classList.remove('ai-panel-focus');
            if (_focusSnap) {
                if (_focusSnap.width) panel.style.width = _focusSnap.width;
                if (_focusSnap.height) panel.style.height = _focusSnap.height;
                _focusSnap = null;
            }
        }
        _syncViewMode();

        _scrollToBottom();
        if (!on) return;
        window.requestAnimationFrame(function() {
            var el = document.getElementById('ai-input');
            if (!el) return;
            try {
                el.focus({ preventScroll: true });
            } catch (_err) {
                el.focus();
            }
        });
    }

    function toggleFocus() {
        if (_pageMode) return;
        if (_focusMode) {
            _setFocusMode(false);
        } else {
            if (!_panelVisible) toggle();
            _setFocusMode(true);
        }
    }

    function toggle() {
        var panel = document.getElementById('ai-panel');
        if (!panel) return;

        ensureAiBindings();

        if (!_panelVisible) {
            if (window.ViewMode && typeof window.ViewMode.closeGraphIfOpen === 'function') {
                window.ViewMode.closeGraphIfOpen();
            }
            _panelVisible = true;
            _freezeForAIPanel(panel);
            panel.classList.add('ai-panel-visible');
            _setRightAreaAiOpen(true);
            if (_focusMode) _setFocusMode(true);
            _syncViewMode();
            _ensureMarkdownReady();
            _scrollToBottom();
            window.requestAnimationFrame(function() {
                var el = document.getElementById('ai-input');
                if (!el) return;
                try {
                    el.focus({ preventScroll: true });
                } catch (_err) {
                    el.focus();
                }
            });
        } else {
            if (_focusMode) _setFocusMode(false);
            _setPageMode(false);
            _panelVisible = false;
            _thawAILayout(panel);
            panel.classList.remove('ai-panel-visible');
            _setRightAreaAiOpen(false);
            _syncViewMode();
        }
    }

    function ensureOpen() {
        var panel = document.getElementById('ai-panel');
        if (!panel) return;
        ensureAiBindings();
        if (!_panelVisible) {
            toggle();
        }
    }

    /** 顶部「对话」页：整块右侧区域交给对话，不缩窄左侧栏、不保留正文并排 */
    function ensurePageOpen() {
        var panel = document.getElementById('ai-panel');
        if (!panel) return;
        ensureAiBindings();

        if (_focusMode) _setFocusMode(false);

        if (!_panelVisible) {
            if (window.ViewMode && typeof window.ViewMode.closeGraphIfOpen === 'function') {
                window.ViewMode.closeGraphIfOpen();
            }
            _panelVisible = true;
            panel.classList.add('ai-panel-visible');
            _setRightAreaAiOpen(true);
        } else if (!_pageMode) {
            /* 从侧栏并排切到整页：还原被缩窄的左侧栏，清理面板内联宽高 */
            _thawAILayout(panel);
        }

        _setPageMode(true);
        _syncViewMode();
        if (window.ChatHistoryModule && typeof window.ChatHistoryModule.refreshList === 'function') {
            window.ChatHistoryModule.refreshList();
        }
        _ensureMarkdownReady();
        _scrollToBottom();
        window.requestAnimationFrame(function() {
            var el = document.getElementById('ai-input');
            if (!el) return;
            try {
                el.focus({ preventScroll: true });
            } catch (_err) {
                el.focus();
            }
        });
    }

    /** 离开整页对话（被其他右侧视图接管时调用）；侧栏并排态不受影响 */
    function closePage() {
        if (!_pageMode) return;
        if (_panelVisible) toggle();
        else _setPageMode(false);
    }

    function _ensureResizersInstalled() {
        if (_resizersInstalled) return;

        var panel = document.getElementById('ai-panel');
        if (!panel) return;

        var leftResizer = document.getElementById('ai-resizer-left');
        var rightResizer = document.getElementById('ai-resizer-right');
        var topResizer = document.getElementById('ai-resizer-top');

        if (leftResizer && !leftResizer.dataset.aiResizeBound) {
            _initResizer(leftResizer, panel, 'left');
            leftResizer.dataset.aiResizeBound = '1';
        }
        if (rightResizer) rightResizer.style.display = 'none';

        if (topResizer && !topResizer.dataset.aiResizeBound) {
            _initTopResizer(topResizer, panel);
            topResizer.dataset.aiResizeBound = '1';
        }

        _resizersInstalled = true;
    }

    function _initResizer(resizerEl: HTMLElement, panel: HTMLElement, side: 'left' | 'right') {
        var startX = 0, startWidth = 0;

        function onMouseDown(e: MouseEvent) {
            e.preventDefault();
            startX = e.clientX;
            startWidth = panel.offsetWidth;
            resizerEl.classList.add('ai-resizer-active');
            document.addEventListener('mousemove', onMouseMove);
            document.addEventListener('mouseup', onMouseUp);
            document.body.style.cursor = 'col-resize';
            document.body.style.userSelect = 'none';
            if (window.Graph3Tier) window.Graph3Tier!.pauseResize!();
        }

        function onMouseMove(e: MouseEvent) {
            var dx = e.clientX - startX;
            var newWidth;
            if (side === 'left') {
                newWidth = startWidth - dx;
            } else {
                newWidth = startWidth + dx;
            }
            newWidth = Math.max(320, Math.min(640, newWidth));
            panel.style.width = newWidth + 'px';
        }

        function onMouseUp() {
            resizerEl.classList.remove('ai-resizer-active');
            document.removeEventListener('mousemove', onMouseMove);
            document.removeEventListener('mouseup', onMouseUp);
            document.body.style.cursor = '';
            document.body.style.userSelect = '';
            if (window.Graph3Tier) window.Graph3Tier!.resumeResize!();
        }

        resizerEl.addEventListener('mousedown', onMouseDown);
    }

    function _initTopResizer(resizerEl: HTMLElement, panel: HTMLElement) {
        var startY = 0, startHeight = 0;

        function onMouseDown(e: MouseEvent) {
            e.preventDefault();
            startY = e.clientY;
            startHeight = panel.offsetHeight;
            resizerEl.classList.add('ai-resizer-active');
            document.addEventListener('mousemove', onMouseMove);
            document.addEventListener('mouseup', onMouseUp);
            document.body.style.cursor = 'ns-resize';
            document.body.style.userSelect = 'none';
            if (window.Graph3Tier) window.Graph3Tier!.pauseResize!();
        }

        function onMouseMove(e: MouseEvent) {
            var dy = e.clientY - startY;
            var newHeight = startHeight - dy;
            var minH = 280;
            var maxH = window.innerHeight - panel.offsetTop;
            newHeight = Math.max(minH, Math.min(maxH, newHeight));
            panel.style.height = newHeight + 'px';
            panel.style.bottom = 'auto';
        }

        function onMouseUp() {
            resizerEl.classList.remove('ai-resizer-active');
            document.removeEventListener('mousemove', onMouseMove);
            document.removeEventListener('mouseup', onMouseUp);
            document.body.style.cursor = '';
            document.body.style.userSelect = '';
            if (window.Graph3Tier) window.Graph3Tier!.resumeResize!();
        }

        resizerEl.addEventListener('mousedown', onMouseDown);
    }

    var _currentStreamEl: HTMLElement | null = null;
    var _streamRawText = '';
    /** 本轮 rag_retrieval 元信息（先于回答流到达），用于检索过程面板 */
    var _pendingRetrieval: RagRetrievalData | null = null;
    /** 检索面板是否已插入当前占位 bubble，避免重复挂载 */
    var _retrievalAttached = false;

    function _renderMarkdownHtml(text: string) {
        if (!text) return '';
        if (window.EditorModule && window.EditorModule.renderMarkdownPreview) {
            return window.EditorModule.renderMarkdownPreview(text);
        }
        return '<pre>' + window.escapeHtml(text) + '</pre>';
    }

    function _modeButtonLabel(targetSource: boolean): string {
        return targetSource
            ? _tr('assistant.viewSource', '源码')
            : _tr('assistant.viewPreview', '预览');
    }

    function _updateModeToggleButton(contentEl: HTMLElement) {
        var bubble = contentEl.closest('.ai-msg');
        if (!bubble) return;
        var btn = bubble.querySelector('.ai-msg-mode-toggle') as HTMLButtonElement | null;
        if (!btn) return;
        var state = (contentEl as AiContentElement).__aiChatState as AssistantContentState | undefined;
        var sourceMode = !!(state && state.sourceMode);
        var targetSource = !sourceMode;
        btn.textContent = (targetSource ? '</> ' : '') + _modeButtonLabel(targetSource);
        btn.title = targetSource
            ? _tr('assistant.viewSourceTitle', '切换为 Markdown 源代码')
            : _tr('assistant.viewPreviewTitle', '切换为 Markdown 预览');
        btn.setAttribute('aria-pressed', sourceMode ? 'true' : 'false');
    }

    function _renderAssistantContent(contentEl: HTMLElement, state: AssistantContentState) {
        (contentEl as AiContentElement).__aiChatState = state;
        contentEl.classList.add('ai-msg-md', 'ai-chat-md');
        contentEl.classList.remove('preview-content');
        contentEl.classList.toggle('ai-msg-source', !!state.sourceMode);
        if (state.sourceMode) {
            contentEl.innerHTML = '<pre class="ai-md-source">' + window.escapeHtml(state.raw || '') + '</pre>';
        } else {
            contentEl.innerHTML = _renderMarkdownHtml(state.raw || '');
            if (state.citations && state.citations.length) {
                _linkifyCitationRefs(contentEl, state.citations);
            }
        }
        _updateModeToggleButton(contentEl);
    }

    function _ensureMessageToolbar(contentEl: HTMLElement) {
        var bubble = contentEl.closest('.ai-msg');
        if (!bubble) return;
        var toolbar = bubble.querySelector('.ai-msg-toolbar') as HTMLElement | null;
        if (!toolbar) {
            toolbar = document.createElement('div');
            toolbar.className = 'ai-msg-toolbar';
            contentEl.insertAdjacentElement('afterend', toolbar);
        }
        toolbar.innerHTML = '';
        var btn = document.createElement('button');
        btn.type = 'button';
        btn.className = 'ai-msg-mode-toggle';
        btn.addEventListener('click', function() {
            var current = (contentEl as AiContentElement).__aiChatState as AssistantContentState | undefined;
            if (!current) return;
            current.sourceMode = !current.sourceMode;
            _renderAssistantContent(contentEl, current);
        });
        toolbar.appendChild(btn);
        _updateModeToggleButton(contentEl);

        var saveBtn = document.createElement('button');
        saveBtn.type = 'button';
        saveBtn.className = 'ai-msg-save-note-btn';
        saveBtn.style.marginLeft = '6px';
        saveBtn.textContent = (window.t && window.t('assistant.saveAsNote')) || '存为笔记';
        var savedPath = '';
        saveBtn.addEventListener('click', async function() {
            if (savedPath) {
                _openNoteFromPath(savedPath, '', '');
                return;
            }
            var state = (contentEl as AiContentElement).__aiChatState as AssistantContentState | undefined;
            if (!state || !state.raw || !state.raw.trim()) return;
            var defaultTitle = (window.t && window.t('assistant.qaArchiveDefaultTitle')) || '知识问答记录';
            var title = _deriveArchiveNoteTitle(bubble as Element, defaultTitle);
            saveBtn.disabled = true;
            try {
                var res = await window.api.createNoteFromDraft(title, '', state.raw, {
                    archive_qa: true,
                    qa_citations: state.citations || []
                });
                if (res && res.success && res.path) {
                    savedPath = String(res.path);
                    saveBtn.textContent = (window.t && window.t('assistant.noteSaved')) || '已保存 · 打开笔记';
                    saveBtn.title = res.message || '';
                } else {
                    saveBtn.textContent = (window.t && window.t('assistant.saveNoteFailed')) || '保存失败';
                    saveBtn.title = (res && res.message) || '';
                }
            } catch (err) {
                saveBtn.textContent = (window.t && window.t('assistant.saveNoteFailed')) || '保存失败';
                saveBtn.title = (err as Error).message || '';
            } finally {
                saveBtn.disabled = false;
            }
        });
        toolbar.appendChild(saveBtn);
        _appendFeedbackControls(toolbar, contentEl);
    }

    function _appendFeedbackControls(toolbar: HTMLElement, contentEl: HTMLElement) {
        var state = (contentEl as AiContentElement).__aiChatState as AssistantContentState | undefined;
        var traceId = state && state.traceId;
        if (!traceId || !window.api || !window.api.answerFeedbackSubmit) return;
        var wrap = document.createElement('span');
        wrap.className = 'ai-msg-feedback';
        var upBtn = document.createElement('button');
        upBtn.type = 'button';
        upBtn.className = 'ai-msg-mode-toggle ai-msg-feedback-btn';
        upBtn.textContent = '👍 ' + _tr('assistant.feedbackUp', '有用');
        upBtn.title = _tr('assistant.feedbackUpTitle', '这条回答有帮助');
        var downBtn = document.createElement('button');
        downBtn.type = 'button';
        downBtn.className = 'ai-msg-mode-toggle ai-msg-feedback-btn';
        downBtn.textContent = '👎 ' + _tr('assistant.feedbackDown', '需改进');
        downBtn.title = _tr('assistant.feedbackDownTitle', '这条回答需要改进');
        var marked = false;
        function setDisabled(disabled: boolean) {
            var buttons = wrap.querySelectorAll('button, input, select');
            for (var i = 0; i < buttons.length; i++) {
                (buttons[i] as HTMLButtonElement | HTMLInputElement | HTMLSelectElement).disabled = disabled;
            }
        }
        function markDone() {
            marked = true;
            wrap.textContent = '';
            var done = document.createElement('span');
            done.className = 'ai-msg-feedback-done';
            done.textContent = _tr('assistant.feedbackDone', '已反馈');
            wrap.appendChild(done);
        }
        function submit(rating: string | number, tags: string[], suggestion: string) {
            if (marked) return;
            setDisabled(true);
            window.api.answerFeedbackSubmit(traceId as string, rating, tags, suggestion).then(function(res: RpcResult) {
                if (res && res.success) {
                    markDone();
                } else {
                    setDisabled(false);
                    upBtn.title = (res && res.message) || _tr('assistant.feedbackFailed', '反馈失败');
                }
            }).catch(function(err: unknown) {
                setDisabled(false);
                upBtn.title = ((err as Error | null)?.message) || _tr('assistant.feedbackFailed', '反馈失败');
            });
        }
        upBtn.addEventListener('click', function() {
            submit('up', [], '');
        });
        downBtn.addEventListener('click', function() {
            if (wrap.querySelector('.ai-msg-feedback-form')) return;
            var form = document.createElement('span');
            form.className = 'ai-msg-feedback-form';
            var select = document.createElement('select');
            select.className = 'ai-msg-feedback-tag';
            var tagOptions: Array<[string, string, string]> = [
                ['', 'assistant.feedbackTagNone', '不指定类型'],
                ['fabricated', 'assistant.feedbackTagFabricated', '编造/无依据'],
                ['citation_misplaced', 'assistant.feedbackTagCitation', '引用错位'],
                ['missing_citation', 'assistant.feedbackTagMissingCitation', '漏引'],
                ['format_error', 'assistant.feedbackTagFormat', '格式错误'],
                ['too_verbose', 'assistant.feedbackTagVerbose', '太啰嗦'],
                ['shape_off', 'assistant.feedbackTagShape', '题型不符'],
                ['missing_evidence', 'assistant.feedbackTagEvidence', '没给到原文']
            ];
            tagOptions.forEach(function(item) {
                var opt = document.createElement('option');
                opt.value = item[0];
                opt.textContent = _tr(item[1], item[2]);
                select.appendChild(opt);
            });
            var input = document.createElement('input');
            input.type = 'text';
            input.className = 'ai-msg-feedback-input';
            input.maxLength = 1000;
            input.placeholder = _tr('assistant.feedbackPrompt', '哪里需要改进？（可选）');
            var sendBtn = document.createElement('button');
            sendBtn.type = 'button';
            sendBtn.className = 'ai-msg-mode-toggle';
            sendBtn.textContent = _tr('assistant.feedbackSubmit', '提交反馈');
            sendBtn.addEventListener('click', function() {
                var tags = select.value ? [select.value] : [];
                submit(2, tags, input.value.trim());
            });
            form.appendChild(select);
            form.appendChild(input);
            form.appendChild(sendBtn);
            wrap.appendChild(form);
            input.focus();
        });
        wrap.appendChild(upBtn);
        wrap.appendChild(downBtn);
        toolbar.appendChild(wrap);
    }

    function _deriveArchiveNoteTitle(bubbleEl: Element | null, fallback: string): string {
        var scope: Element | null = bubbleEl;
        var found = '';
        var hops = 0;
        while (scope && hops < 4 && !found) {
            var sib = scope.previousElementSibling;
            while (sib) {
                if (sib.classList && (sib.classList.contains('ai-user') || sib.querySelector('.ai-user'))) {
                    found = (sib.textContent || '').trim();
                    break;
                }
                sib = sib.previousElementSibling;
            }
            if (!found) {
                scope = scope.parentElement;
                hops += 1;
            }
        }
        if (!found && bubbleEl && bubbleEl.parentElement) {
            var users = bubbleEl.parentElement.querySelectorAll('.ai-user');
            if (users.length) found = (users[users.length - 1].textContent || '').trim();
        }
        var clean = found.replace(/\s+/g, ' ').replace(/^(你|You|用户)[：:\s]+/, '').trim();
        return (clean || fallback).slice(0, 30);
    }

    function _setAssistantMarkdown(contentEl: HTMLElement | null, text: string) {
        if (!contentEl) return;
        var existing = (contentEl as AiContentElement).__aiChatState as AssistantContentState | undefined;
        var state: AssistantContentState = existing || {
            raw: '',
            sourceMode: false,
            citations: []
        };
        state.raw = text || '';
        _renderAssistantContent(contentEl, state);
    }

    function _setPlainText(contentEl: HTMLElement | null, text: string) {
        if (!contentEl) return;
        (contentEl as AiContentElement).__aiChatState = null;
        contentEl.classList.remove('ai-msg-md', 'ai-chat-md', 'preview-content', 'ai-msg-source');
        contentEl.textContent = text || '';
    }

    function _applyAssistantDone(
        contentEl: HTMLElement | null,
        raw: string,
        citations?: RagCitation[],
        quality?: RagCitationQuality,
        suggestions?: string[],
        traceId?: string
    ) {
        if (!contentEl) return;
        var state: AssistantContentState = {
            raw: raw || '',
            sourceMode: false,
            citations: citations || [],
            traceId: traceId || ''
        };
        contentEl.classList.remove('ai-typing');
        _renderAssistantContent(contentEl, state);
        _ensureMessageToolbar(contentEl);
        if (state.citations.length) {
            _renderCitations(contentEl, state.citations, quality);
        }
        if (suggestions && suggestions.length) {
            _renderSuggestionChips(contentEl, suggestions);
        }
        _ensureMarkdownReady().then(function() {
            if ((contentEl as AiContentElement).__aiChatState === state && !state.sourceMode) {
                _renderAssistantContent(contentEl, state);
            }
        });
    }

    function _appendCooldownRetryButton(containerEl: HTMLElement) {
        if (!containerEl) return;
        var btn = document.createElement('button');
        btn.type = 'button';
        btn.className = 'btn btn-sm ai-cooldown-retry-btn';
        btn.textContent = (window.t && window.t('assistant.retryNow')) || '立即重试';
        btn.style.marginTop = '8px';
        btn.addEventListener('click', function(e) {
            e.preventDefault();
            e.stopPropagation();
            btn.disabled = true;
            btn.remove();
            if (_lastSentPayload) {
                var retryOptions = Object.assign({}, _lastSentPayload.options || {}, { forceRetry: true });
                sendMessage(_lastSentPayload.question, retryOptions as RagChatRequestOptions);
            }
        });
        containerEl.appendChild(btn);
    }

    function sendMessage(questionOverride?: string, options?: RagChatRequestOptions) {
        if (_isStreaming) return;
        options = options || {};

        var input = document.getElementById('ai-input') as HTMLInputElement | null;
        if (!input) return;
        var question = String(questionOverride || input.value || '').trim();
        if (!question) return;

        if (!questionOverride) input.value = '';

        _ensureMarkdownReady();

        /* 新一轮提问开始：清除上一轮追问 chips 与检索元信息 */
        _clearSuggestionChips();
        _pendingRetrieval = null;
        _retrievalAttached = false;

        addUserMessage(question);
        /* 上送最近 12 条：后端主题锚定需要 >6 条历史才能提取锚点词（P4），
           prompt 内历史仍由后端 _limited_history 截取最近 6 条，互不影响 */
        var requestHistory = _chatHistory.slice(-12).map(function(message) {
            return {
                role: message.role,
                content: String(message.content || '').slice(0, 1200)
            };
        });
        _chatHistory.push({ role: 'user', content: question });
        var conversationId = '';
        if (window.ChatHistoryModule && typeof window.ChatHistoryModule.onUserMessage === 'function') {
            conversationId = window.ChatHistoryModule.onUserMessage(question);
        }

        _isStreaming = true;
        _streamRawText = '';
        const assistantEl = addAssistantMessage()!;
        _currentStreamEl = assistantEl;

        var topics = _extractTopics();
        var currentFile = _extractCurrentFile();

        options.history = requestHistory;
        if (conversationId) options.sessionId = conversationId;
        _lastSentPayload = { question: question, options: Object.assign({}, options) };
        window.api.ragChat(question, topics, null, currentFile, options).then(function(result) {
            if (result && result.started) {
                setTimeout(function() {
                    if (_isStreaming && _currentStreamEl === assistantEl && !_streamRawText) {
                        _isStreaming = false;
                        _setPlainText(assistantEl, window.t('assistant.timeout'));
                        assistantEl.classList.remove('ai-typing');
                        _currentStreamEl = null;
                    }
                }, 180000);
                return;
            }
            if (result && result.success === false) {
                _isStreaming = false;
                _setPlainText(assistantEl, result.message || window.t('assistant.requestFailed'));
                assistantEl.classList.remove('ai-typing');
            }
        }).catch(function(err) {
            _isStreaming = false;
            var msg = (err && err.message) ? err.message : String(err || window.t('common.unknownError'));
            _setPlainText(assistantEl, window.t('assistant.requestFailedMsg', { message: msg }));
            assistantEl.classList.remove('ai-typing');
        });
    }

    function ask(question: string) {
        ensureOpen();
        var input = document.getElementById('ai-input') as HTMLInputElement | null;
        if (input) input.value = '';
        sendMessage(question);
    }

    function askSelection(selection: string, options?: { route?: string; context?: string }) {
        ensureOpen();
        var selected = String(selection || '').trim();
        if (!selected) return;
        sendMessage(selected, {
            selectionLookup: true,
            selectionRoute: (options && options.route) || 'auto',
            selectionContext: (options && options.context) || ''
        });
    }

    function _extractTopics(): string[] | null {
        if (!window.AppState || !window.AppState.lastTopicData) return null;
        var data = window.AppState.lastTopicData;
        if (typeof data === 'string') {
            try { data = JSON.parse(data); } catch (_e) { return null; }
        }
        if (!data || !data.topics) return null;
        return data.topics.map(function(t: { name?: string }) { return t.name || ''; });
    }

    function _extractCurrentFile() {
        if (!window.AppState || !window.AppState.selectedFilePath) return "";
        return window.AppState.selectedFilePath;
    }

    function _speakerLabel(role: string) {
        if (role === 'user') {
            return (window.t && window.t('assistant.userLabel')) || '你';
        }
        if (role === 'system') {
            return (window.t && window.t('assistant.system')) || '系统';
        }
        return (window.t && window.t('assistant.name')) || 'RAG助手';
    }

    function _buildUserMessageEl(text: string): HTMLElement {
        var bubble = document.createElement('div');
        bubble.className = 'ai-chat-line ai-msg ai-user';
        bubble.setAttribute('aria-label', _speakerLabel('user'));
        var content = document.createElement('div');
        content.className = 'ai-msg-content';
        content.textContent = text;
        bubble.appendChild(content);
        return bubble;
    }

    function _buildSystemMessageEl(text: string): HTMLElement {
        var div = document.createElement('div');
        div.className = 'ai-chat-line ai-msg ai-system';
        var content = document.createElement('span');
        content.className = 'ai-msg-content';
        content.textContent = text;
        div.appendChild(content);
        return div;
    }

    function _buildAssistantHistoryEl(message: ChatConversationMessage): HTMLElement {
        var bubble = document.createElement('div');
        bubble.className = 'ai-chat-line ai-msg ai-assistant';
        bubble.setAttribute('aria-label', _speakerLabel('assistant'));
        var content = document.createElement('div');
        content.className = 'ai-msg-content ai-msg-md ai-chat-md';
        bubble.appendChild(content);
        _applyAssistantDone(
            content,
            String(message.content || ''),
            Array.isArray(message.citations) ? message.citations : [],
            message.citation_quality,
            Array.isArray(message.suggestions) ? message.suggestions : [],
            message.trace_id || ''
        );
        return bubble;
    }

    function addUserMessage(text: string) {
        var container = document.getElementById('ai-panel-messages');
        if (!container) return;
        container.appendChild(_buildUserMessageEl(text));
        _scrollToBottom();
    }

    function addAssistantMessage(): HTMLElement | null {
        var container = document.getElementById('ai-panel-messages');
        if (!container) return null;
        var bubble = document.createElement('div');
        bubble.className = 'ai-chat-line ai-msg ai-assistant';
        bubble.setAttribute('aria-label', _speakerLabel('assistant'));
        var content = document.createElement('div');
        content.className = 'ai-msg-content ai-typing';
        bubble.appendChild(content);
        container.appendChild(bubble);
        _scrollToBottom();
        return content;
    }

    function addSystemMessage(text: string) {
        var container = document.getElementById('ai-panel-messages');
        if (!container) return;
        container.appendChild(_buildSystemMessageEl(text));
        _scrollToBottom();
    }

    function resetConversation() {
        if (_isStreaming) return;
        var container = document.getElementById('ai-panel-messages');
        if (container) container.innerHTML = '';
        _chatHistory = [];
        _currentStreamEl = null;
        _streamRawText = '';
        _pendingRetrieval = null;
        _retrievalAttached = false;
    }

    function renderHistoryMessages(messages: ChatConversationMessage[], options?: { prepend?: boolean }) {
        var container = document.getElementById('ai-panel-messages');
        if (!container) return;
        var prepend = !!(options && options.prepend);
        if (!prepend) {
            container.innerHTML = '';
            _chatHistory = [];
        }
        var fragment = document.createDocumentFragment();
        var addedHistory: Array<{ role: string; content: string }> = [];
        (Array.isArray(messages) ? messages : []).forEach(function(message) {
            if (!message) return;
            if (message.role === 'user') {
                var userText = String(message.content || '');
                fragment.appendChild(_buildUserMessageEl(userText));
                addedHistory.push({ role: 'user', content: userText });
            } else if (message.role === 'assistant') {
                var assistantText = String(message.content || '');
                fragment.appendChild(_buildAssistantHistoryEl(message));
                addedHistory.push({ role: 'assistant', content: assistantText });
            } else if (message.role === 'system') {
                fragment.appendChild(_buildSystemMessageEl(String(message.content || '')));
            }
        });
        if (prepend) {
            if (container.firstChild) container.insertBefore(fragment, container.firstChild);
            else container.appendChild(fragment);
            if (addedHistory.length) _chatHistory = addedHistory.concat(_chatHistory);
        } else {
            container.appendChild(fragment);
            _chatHistory = addedHistory;
            _ensureMarkdownReady();
            _scrollToBottom();
        }
    }

    function focusInput() {
        window.requestAnimationFrame(function() {
            var el = document.getElementById('ai-input') as HTMLTextAreaElement | null;
            if (!el) return;
            try {
                el.focus({ preventScroll: true });
            } catch (_err) {
                el.focus();
            }
        });
    }

    function _scrollToBottom() {
        /* 实际滚动容器是 .ai-panel-body（overflow-y:auto），不是 .ai-panel-messages */
        var sc = document.querySelector('#inspector-content-ai .ai-panel-body')
            || document.querySelector('#ai-panel .ai-panel-body');
        if (sc) sc.scrollTop = sc.scrollHeight;
    }

    function _scrollToBottomIfNearBottom() {
        /* 用户上翻阅读时不要打断滚动；仅接近底部才跟随 */
        var sc = document.querySelector('#inspector-content-ai .ai-panel-body')
            || document.querySelector('#ai-panel .ai-panel-body');
        if (!sc) return;
        var nearBottom = sc.scrollHeight - sc.scrollTop - sc.clientHeight < 120;
        if (nearBottom) sc.scrollTop = sc.scrollHeight;
    }

    /* 流式渲染节流：逐 token 全量 parse+innerHTML 是 O(n²)，改为 200ms 节流
       重渲染 + 结束强制 flush（长回答渲染次数从 token 数降到秒级） */
    var _streamRenderTimer: number | null = null;
    var _streamRenderPending = false;

    function _scheduleStreamRender() {
        if (_streamRenderPending) return;
        _streamRenderPending = true;
        _streamRenderTimer = setTimeout(function() {
            _streamRenderPending = false;
            _streamRenderTimer = null;
            if (_currentStreamEl) {
                _setAssistantMarkdown(_currentStreamEl, _streamRawText);
                _scrollToBottomIfNearBottom();
            }
        }, 200);
    }

    function _flushStreamRender() {
        if (_streamRenderTimer) {
            clearTimeout(_streamRenderTimer);
            _streamRenderTimer = null;
        }
        _streamRenderPending = false;
        if (_currentStreamEl) {
            _setAssistantMarkdown(_currentStreamEl, _streamRawText);
            _scrollToBottom();
        }
    }

    function handleEvent(eventData: RagChatEvent) {
        if (!eventData) return;

        if (eventData.type === 'rag_retrieval') {
            /* 检索元信息先于 chunk 到达：缓存并立即挂到占位 bubble 上（折叠面板骨架） */
            _pendingRetrieval = eventData.data || {};
            if (_currentStreamEl && !_retrievalAttached) {
                _attachRetrievalPanel(_currentStreamEl, _pendingRetrieval);
                _retrievalAttached = true;
            }
        } else if (eventData.type === 'rag_chat_chunk') {
            if (_currentStreamEl) {
                _streamRawText += eventData.token || '';
                _scheduleStreamRender();
            }
        } else if (eventData.type === 'rag_chat_done') {
            _isStreaming = false;
            if (_currentStreamEl) {
                _currentStreamEl.classList.remove('ai-typing');
                var answerText = eventData.answer || _streamRawText || '';
                _flushStreamRender();
                /* 用最终 answerText 覆盖节流渲染结果（可能比 _streamRawText 更完整） */
                var citations = eventData.citations && eventData.citations.length > 0 ? eventData.citations : [];
                var suggestions = eventData.suggestions && eventData.suggestions.length > 0 ? eventData.suggestions : [];
                var traceId = eventData.trace_id || '';
                _applyAssistantDone(
                    _currentStreamEl,
                    answerText,
                    citations,
                    eventData.citation_quality,
                    suggestions,
                    traceId
                );
                _chatHistory.push({ role: 'assistant', content: answerText });
                if (window.ChatHistoryModule && typeof window.ChatHistoryModule.onAssistantMessage === 'function') {
                    window.ChatHistoryModule.onAssistantMessage(answerText, {
                        citations: citations,
                        citation_quality: eventData.citation_quality,
                        suggestions: suggestions,
                        trace_id: traceId
                    });
                }
                /* 兜底：若检索事件晚于 bubble 创建后仍未挂载，则在回答完成时补挂（位置仍在顶部） */
                if (_pendingRetrieval && !_retrievalAttached) {
                    _attachRetrievalPanel(_currentStreamEl, _pendingRetrieval);
                    _retrievalAttached = true;
                }
            }
            _streamRawText = '';
            _currentStreamEl = null;
            _pendingRetrieval = null;
            _retrievalAttached = false;
        } else if (eventData.type === 'rag_error') {
            _isStreaming = false;
            if (_currentStreamEl) {
                var errMsg = eventData.message || window.t('assistant.requestFailed');
                _setPlainText(_currentStreamEl, errMsg);
                _currentStreamEl.classList.remove('ai-typing');
                var isCooldown = !!eventData.cooldown || /^(\[冷却\]|\[Cooldown\])/.test(errMsg);
                if (isCooldown) {
                    _appendCooldownRetryButton(_currentStreamEl);
                }
            }
            _streamRawText = '';
            _currentStreamEl = null;
            _pendingRetrieval = null;
            _retrievalAttached = false;
        } else if (eventData.type === 'rag_index_built') {
            var indexPayload = eventData.data || eventData;
            _indexBuilt = !!indexPayload.success;
            if (_indexBuilt) {
                addSystemMessage(window.t('assistant.indexBuildDone', { count: indexPayload.chunk_count || 0 }));
            } else {
                var failMessage = indexPayload.message || window.t('common.unknownError');
                addSystemMessage(window.t('assistant.indexBuildFailed', { message: failMessage }));
            }
        } else if (eventData.type === 'rag_index_needs_rebuild') {
            addSystemMessage(eventData.message || window.t('assistant.indexBuildFailed', { message: '' }));
        } else if (eventData.type === 'rag-index-progress') {
            var pct = eventData.data && eventData.data.percent || 0;
            var msg = eventData.data && eventData.data.message || '';
            addSystemMessage(window.t('assistant.indexProgress', { percent: pct, message: msg }));
        }

    }

    function _estimateIndexTime() {
        // Rough estimate: ~0.5s per file for chunking + embedding on M-series Mac,
        // 以 100 篇笔记为基线（文件树计数不可靠时保守估计）
        var seconds = Math.max(10, 100 * 0.5);
        if (seconds < 60) {
            return Math.ceil(seconds) + '秒';
        }
        return Math.ceil(seconds / 60) + '分钟';
    }

    function rebuildIndex() {
        addSystemMessage(window.t('assistant.indexBuilding', { estimate: _estimateIndexTime() }));
        window.api.ragRebuildIndex().catch(function(err) {
            addSystemMessage(window.t('assistant.indexRequestFailed', { message: err.message }));
        });
    }

    /** window.t 对缺失 key 会返回 key 本身，这里提供中文兜底文案 */
    function _tr(key: string, fallback: string) {
        var v = window.t ? window.t(key) : '';
        return (v && v !== key) ? v : fallback;
    }

    function _scoreText(value: number | null | undefined) {
        var n = Number(value);
        return isFinite(n) ? n.toFixed(3) : '-';
    }

    function _clearSuggestionChips() {
        var container = document.getElementById('ai-panel-messages');
        if (!container) return;
        var rows = container.querySelectorAll('.ai-suggestion-chips');
        for (var i = 0; i < rows.length; i++) {
            rows[i].parentNode!.removeChild(rows[i]);
        }
    }

    /** P4：在当前回答 bubble 的引用区下方渲染一行追问 chips，点击即以该文本发起新一轮提问 */
    function _renderSuggestionChips(contentEl: HTMLElement | null, suggestions?: string[]) {
        if (!contentEl || !suggestions || !suggestions.length) return;
        var bubble = contentEl.closest('.ai-msg');
        if (!bubble || bubble.querySelector('.ai-suggestion-chips')) return;

        var items = [];
        for (var i = 0; i < suggestions.length && items.length < 3; i++) {
            var text = String(suggestions[i] == null ? '' : suggestions[i]).trim();
            if (text) items.push(text);
        }
        if (!items.length) return;

        var row = document.createElement('div');
        row.className = 'ai-suggestion-chips';
        items.forEach(function(suggestion) {
            var chip = document.createElement('button');
            chip.type = 'button';
            chip.className = 'ai-suggestion-chip';
            chip.textContent = suggestion; /* textContent 天然转义 */
            chip.title = suggestion;
            chip.addEventListener('click', function() {
                if (_isStreaming) return;
                sendMessage(suggestion);
            });
            row.appendChild(chip);
        });
        bubble.appendChild(row);
    }

    /** P9：在回答 bubble 顶部（引用区之上）插入默认折叠的检索过程面板 */
    function _attachRetrievalPanel(contentEl: HTMLElement | null, data: RagRetrievalData) {
        if (!contentEl || !data) return;
        var bubble = contentEl.closest('.ai-msg');
        if (!bubble || bubble.querySelector('.ai-retrieval-details')) return;

        var esc = window.escapeHtml;
        var escAttr = window.escapeAttr || window.escapeHtml;
        var debug = data.retrieval_debug || {};

        var badges = '';
        if (debug.cached) {
            badges += '<span class="ai-retrieval-badge ai-retrieval-badge-cached">'
                + esc(_tr('assistant.retrievalCached', '缓存命中')) + '</span>';
        }
        if (debug.legacy_cache) {
            badges += '<span class="ai-retrieval-badge ai-retrieval-badge-degraded">'
                + esc(_tr('assistant.retrievalDegraded', '部分中间数据缺失')) + '</span>';
        }
        /* 可选召回通道（LightRAG / 图谱扩展 / HyDE）失败时静默退回普通检索，
           在这里点名，避免"答案变差但看不出原因"。 */
        var degradedChannels = data.degraded || [];
        if (degradedChannels.length) {
            var channelNames: Record<string, string> = {
                lightrag: 'LightRAG',
                lightrag_sync: _tr('assistant.retrievalDegradedLightragSync', 'LightRAG 同步'),
                graph_expand: _tr('assistant.retrievalDegradedGraph', '图谱扩展'),
                hyde: 'HyDE',
                object_context: _tr('assistant.retrievalDegradedObjects', '语义对象'),
                relation_context: _tr('assistant.retrievalDegradedRelations', '关系证据'),
                relation_paths: _tr('assistant.retrievalDegradedPaths', '关系路径'),
                topic_overview: _tr('assistant.retrievalDegradedOverview', '主题全景'),
                topic_anchoring: _tr('assistant.retrievalDegradedTopicAnchoring', '主题锚定'),
                index_query: _tr('assistant.retrievalDegradedIndexQuery', '索引查询'),
                reranker: _tr('assistant.retrievalDegradedReranker', '精排模型'),
                web_search: _tr('assistant.retrievalDegradedWebSearch', '联网搜索'),
            };
            var channelLabels = degradedChannels.map(function(name: string) {
                return channelNames[name] || name;
            }).join(' / ');
            badges += '<span class="ai-retrieval-badge ai-retrieval-badge-degraded" title="'
                + escAttr(_tr('assistant.retrievalDegradedHint', '本次回答已降级为普通检索')) + '">'
                + esc(_tr('assistant.retrievalDegradedChannels', '已降级') + '：' + channelLabels) + '</span>';
        }

        var rows = '';
        function addRow(label: string, value: string | number | null | undefined) {
            if (value === '' || value == null) return;
            rows += '<div class="ai-retrieval-row"><span class="ai-retrieval-label">' + esc(label) + '</span>'
                + '<span class="ai-retrieval-value">' + esc(value) + '</span></div>';
        }

        addRow(_tr('assistant.retrievalIntent', '意图分类'), data.intent || '-');

        var hydeOn = !!(debug.hyde_enabled != null ? debug.hyde_enabled : data.hyde_enabled);
        var hydeQuery = debug.hyde_query != null ? debug.hyde_query : data.hyde_query;
        var hydeText = hydeOn
            ? (_tr('assistant.retrievalHydeOn', '已触发') + (hydeQuery ? ' · ' + hydeQuery : ''))
            : _tr('assistant.retrievalHydeOff', '未触发');
        addRow('HyDE', hydeText);

        var funnel = [debug.raw_hits, debug.mmr_kept, debug.final].map(function(n) {
            return n == null ? '-' : esc(String(n));
        }).join(' <span class="ai-retrieval-arrow">→</span> ');
        rows += '<div class="ai-retrieval-row"><span class="ai-retrieval-label">'
            + esc(_tr('assistant.retrievalFunnel', '候选收敛')) + '</span>'
            + '<span class="ai-retrieval-value">' + funnel + '</span></div>';

        if (debug.anchor_terms && debug.anchor_terms.length) {
            var terms = '';
            debug.anchor_terms.forEach(function(term: string) {
                terms += '<span class="ai-retrieval-term">' + esc(String(term == null ? '' : term)) + '</span>';
            });
            rows += '<div class="ai-retrieval-row"><span class="ai-retrieval-label">'
                + esc(_tr('assistant.retrievalAnchors', '锚点词')) + '</span>'
                + '<span class="ai-retrieval-value ai-retrieval-terms">' + terms + '</span></div>';
        }

        var sources = data.top_sources || [];
        if (sources.length) {
            var listHtml = '';
            sources.forEach(function(src: RagRetrievalSource) {
                src = src || {};
                var path = String(src.path || '');
                var section = String(src.section_title || '');
                listHtml += '<div class="ai-retrieval-source">'
                    + '<span class="ai-retrieval-source-path" title="' + escAttr(path) + '">' + esc(path) + '</span>'
                    + (section ? '<span class="ai-retrieval-source-section">' + esc(section) + '</span>' : '')
                    + '<span class="ai-retrieval-source-score">'
                    + esc(_scoreText(src.score)) + ' / ' + esc(_scoreText(src.rerank_score)) + '</span>'
                    + '</div>';
            });
            rows += '<div class="ai-retrieval-sources">'
                + '<div class="ai-retrieval-label">' + esc(_tr('assistant.retrievalSources', 'Top 片段')) + '</div>'
                + listHtml + '</div>';
        }

        var details = document.createElement('details');
        details.className = 'ai-retrieval-details';
        details.innerHTML = '<summary class="ai-retrieval-summary">'
            + '<span class="ai-retrieval-title">' + esc(_tr('assistant.retrievalTitle', '检索过程')) + '</span>'
            + badges + '</summary>'
            + '<div class="ai-retrieval-body">' + rows + '</div>';
        /* 顶部插入：回答流式渲染只重写 content 元素 innerHTML，面板位置保持稳定 */
        bubble.insertBefore(details, bubble.firstChild);
    }

    function _openNoteFromPath(filePath: string | undefined, displayName: string, sectionTitle: string) {
        if (!filePath) return;
        var name = displayName || filePath.split('/').pop() || filePath;
        window._pendingSectionLocate = sectionTitle || '';
        if (window.TreeModule && window.TreeModule.selectFile) {
            window.TreeModule.selectFile(filePath, name);
            _locatePendingSection();
            return;
        }
        if (window.api && window.api.onFileSelected) {
            window.api.onFileSelected(filePath);
        }
    }

    // P0: locate a cited answer back to the exact section in the opened note.
    // The note renders asynchronously (preview markdown or tiptap editor), so we
    // poll for the heading for a short window and scroll/highlight it when found.
    function _locatePendingSection() {
        var sectionTitle = window._pendingSectionLocate || '';
        window._pendingSectionLocate = '';
        if (!sectionTitle) return;
        var attempts = 0;
        var timer = setInterval(function() {
            attempts += 1;
            if (_locateSectionInDocument(sectionTitle) || attempts > 12) {
                clearInterval(timer);
            }
        }, 300);
    }

    function _locateSectionInDocument(sectionTitle: string) {
        var segments = String(sectionTitle).split('>').map(function(s) { return s.trim(); }).filter(Boolean);
        var wanted = segments[segments.length - 1];
        if (!wanted) return false;
        var containers = [];
        var preview = document.getElementById('preview-content');
        if (preview && preview.style.display !== 'none') containers.push(preview);
        var tiptapWrap = document.getElementById('tiptap-editor-container');
        if (tiptapWrap && tiptapWrap.style.display !== 'none') {
            containers.push(tiptapWrap.querySelector('.tiptap') || tiptapWrap);
        }
        if (!containers.length) return false;
        var i, j;
        for (i = 0; i < containers.length; i++) {
            var heads = containers[i].querySelectorAll('h1, h2, h3, h4, h5, h6');
            for (j = 0; j < heads.length; j++) {
                var text = (heads[j].textContent || '').replace(/\s+/g, ' ').trim();
                if (text === wanted || text.indexOf(wanted + ' ') === 0) {
                    heads[j].scrollIntoView({ behavior: 'smooth', block: 'center' });
                    heads[j].classList.add('ai-locate-flash');
                    (function(el) {
                        setTimeout(function() { el.classList.remove('ai-locate-flash'); }, 2200);
                    })(heads[j]);
                    return true;
                }
            }
        }
        return false;
    }

    /** 引用条目的行号提示（后端 chunk 带 start_line/end_line 时才显示）。 */
    function _citationLineHint(cite: RagCitation): string {
        if (!cite) return '';
        var start = Number(cite.start_line) || 0;
        var end = Number(cite.end_line) || 0;
        if (start <= 0) return '';
        if (end > start) {
            return window.t ? window.t('assistant.citationLineRange', { start: start, end: end }) : '';
        }
        return window.t ? window.t('assistant.citationLine', { line: start }) : '';
    }

    function _linkifyCitationRefs(contentEl: HTMLElement | null, citations?: RagCitation[]) {
        if (!contentEl || !citations || !citations.length) return;

        var byIndex: Record<string, RagCitation> = {};
        citations.forEach(function(cite: RagCitation) {
            if (cite && cite.index != null && (cite.file_path || cite.object_id || cite.url)) {
                byIndex[String(cite.index)] = cite;
            }
        });
        if (!Object.keys(byIndex).length) return;

        var re = /\[([OR]?)(\d+)\]/g;
        var walker = document.createTreeWalker(contentEl, NodeFilter.SHOW_TEXT, null);
        var textNodes = [];
        while (walker.nextNode()) {
            var candidateNode = walker.currentNode;
            var ancestorTags: string[] = [];
            var parentEl = candidateNode.parentElement;
            while (parentEl) {
                ancestorTags.push(parentEl.tagName);
                parentEl = parentEl.parentElement;
            }
            if (shouldLinkifyCitationNode(ancestorTags)) {
                textNodes.push(candidateNode);
            }
        }

        textNodes.forEach(function(node) {
            var text = node.textContent || '';
            if (!/\[[OR]?\d+\]/.test(text)) return;

            var frag = document.createDocumentFragment();
            var last = 0;
            var match;
            re.lastIndex = 0;
            while ((match = re.exec(text)) !== null) {
                if (match.index > last) {
                    frag.appendChild(document.createTextNode(text.slice(last, match.index)));
                }
                var key = (match[1] || '') + match[2];
                var cite = byIndex[key];
                if (cite) {
                    var ref = document.createElement('button');
                    ref.type = 'button';
                    ref.className = citationRefClassName(cite);
                    ref.setAttribute('data-citation-kind', citationOriginKind(cite));
                    ref.textContent = match[0];
                    var refHint = _citationLineHint(cite);
                    var originLabel = window.t ? window.t(citationOriginLabelKey(cite)) : '';
                    var kbLabel = cite.external_workspace && cite.kb_name && window.t
                        ? window.t('assistant.citationKbOrigin', { name: cite.kb_name })
                        : '';
                    ref.title = [
                        originLabel,
                        kbLabel,
                        cite.source_label || cite.file_name || cite.file_path || cite.url,
                        refHint
                    ]
                        .filter(Boolean)
                        .join(' · ');
                    (function(c) {
                        ref.addEventListener('click', function(e) {
                            e.preventDefault();
                            if (c.url) {
                                window.open(c.url, '_blank', 'noopener,noreferrer');
                                return;
                            }
                            if (_openCitationObject(c)) return;
                            _openCitationNote(c);
                        });
                    })(cite);
                    frag.appendChild(ref);
                } else {
                    frag.appendChild(document.createTextNode(match[0]));
                }
                last = re.lastIndex;
            }
            if (last < text.length) {
                frag.appendChild(document.createTextNode(text.slice(last)));
            }
            node.parentNode!.replaceChild(frag, node);
        });
    }

    function _openCitationObject(cite: RagCitation | undefined): boolean {
        if (!cite || cite.source_type !== 'object' || !cite.object_id) return false;
        if (cite.external_workspace) return false;
        if (!window.SemanticWorkbenchModule || !window.SemanticWorkbenchModule.openObject) return false;
        if (!window.SemanticWorkbenchModule.isEnabled()) return false;
        if (cite.object_kind !== 'entity' && cite.object_kind !== 'concept') return false;
        window.SemanticWorkbenchModule.openObject(cite.object_kind, cite.object_id);
        return true;
    }

    function _openCitationNote(cite: RagCitation | undefined) {
        if (!cite) return;
        if (cite.external_workspace) {
            if (!cite.file_path) {
                window.updateStatus(window.t('assistant.externalCitationFromKb', {
                    kb: cite.kb_name || cite.workspace || ''
                }));
                return;
            }
            void _openExternalCitationPreview(cite);
            return;
        }
        _openNoteFromPath(
            cite.file_path,
            cite.source_label || cite.file_name || '',
            cite.section_title || ''
        );
    }

    function _stripFrontmatterForPreview(text: string): string {
        var normalized = String(text || '').replace(/^\ufeff/, '');
        var match = normalized.match(/^---\r?\n[\s\S]*?\r?\n---\r?\n?/);
        return match ? normalized.slice(match[0].length) : normalized;
    }

    async function _openExternalCitationPreview(cite: RagCitation) {
        if (!window.api || !window.api.readFileRaw) return;
        var kbName = cite.kb_name || '';
        try {
            var result = await window.api.readFileRaw(cite.file_path || '', cite.workspace || '');
            if (!result || !result.success) {
                window.updateStatus(window.t('assistant.externalCitationLoadFailed', {
                    message: (result && result.message) || window.t('common.unknownError')
                }));
                return;
            }
            var text = window.b64DecodeUtf8(result.content || '');
            var body = _stripFrontmatterForPreview(text);
            var html = window.EditorModule && typeof window.EditorModule.renderMarkdownPreview === 'function'
                ? window.EditorModule.renderMarkdownPreview(body)
                : '<pre>' + window.escapeHtml(body) + '</pre>';
            _showExternalCitationModal(kbName, cite.file_path || '', html);
        } catch (e) {
            window.updateStatus(window.t('assistant.externalCitationLoadFailed', {
                message: (e as Error).message || String(e)
            }));
        }
    }

    function _showExternalCitationModal(kbName: string, filePath: string, bodyHtml: string) {
        var existing = document.getElementById('external-citation-modal');
        if (existing) existing.remove();
        var overlay = document.createElement('div');
        overlay.id = 'external-citation-modal';
        overlay.className = 'external-citation-modal';
        overlay.style.cssText = 'position:fixed;inset:0;z-index:9999;display:flex;align-items:center;justify-content:center;padding:24px;background:rgba(0,0,0,0.45)';

        var dialog = document.createElement('div');
        dialog.className = 'external-citation-dialog';
        dialog.style.cssText = 'display:flex;flex-direction:column;width:min(820px,92vw);max-height:82vh;border-radius:10px;background:var(--surface,#fff);color:var(--text,#222);box-shadow:0 12px 40px rgba(0,0,0,0.28);overflow:hidden';

        var header = document.createElement('div');
        header.style.cssText = 'display:flex;align-items:center;gap:8px;padding:10px 14px;border-bottom:1px solid var(--border,#ddd);';
        var title = document.createElement('span');
        title.className = 'external-citation-title';
        title.style.cssText = 'flex:1;min-width:0;overflow:hidden;text-overflow:ellipsis;white-space:nowrap;font-size:13px;';
        title.textContent = (kbName ? kbName + ' · ' : '') + filePath;
        title.title = title.textContent;
        var readonlyTag = document.createElement('span');
        readonlyTag.className = 'external-citation-readonly';
        readonlyTag.style.cssText = 'font-size:12px;color:var(--text-muted,#888);white-space:nowrap;';
        readonlyTag.textContent = window.t ? window.t('assistant.externalCitationReadOnly') : '';
        var closeBtn = document.createElement('button');
        closeBtn.type = 'button';
        closeBtn.className = 'btn btn-secondary external-citation-close';
        closeBtn.textContent = '×';
        closeBtn.style.cssText = 'padding:0 8px;line-height:22px;';
        header.appendChild(title);
        header.appendChild(readonlyTag);
        header.appendChild(closeBtn);

        var content = document.createElement('div');
        content.className = 'external-citation-body';
        content.style.cssText = 'padding:14px 18px;overflow:auto;font-size:14px;line-height:1.65;';
        content.innerHTML = bodyHtml;

        dialog.appendChild(header);
        dialog.appendChild(content);
        overlay.appendChild(dialog);
        document.body.appendChild(overlay);

        function close() {
            document.removeEventListener('keydown', onKey);
            overlay.remove();
        }
        function onKey(ev: KeyboardEvent) {
            if (ev.key === 'Escape') close();
        }
        closeBtn.addEventListener('click', close);
        overlay.addEventListener('click', function(ev) {
            if (ev.target === overlay) close();
        });
        document.addEventListener('keydown', onKey);
    }

    function _citationQualityText(quality: RagCitationQuality | undefined, citationCount: number) {
        var q = quality || {};
        var level = q.level || (citationCount ? 'balanced' : 'none');
        var count = q.source_count || citationCount || 0;
        var key = 'assistant.citationQuality.' + level;
        return window.t ? window.t(key, { count: count }) : '';
    }

    function _renderCitations(contentEl: HTMLElement | null, citations?: RagCitation[], quality?: RagCitationQuality) {
        if (!contentEl || !citations || citations.length === 0) return;
        var bubble = contentEl.closest('.ai-msg');
        if (!bubble) return;

        var container = document.createElement('div');
        container.className = 'ai-citations';

        var header = document.createElement('div');
        header.className = 'ai-citations-header';
        var title = document.createElement('span');
        title.textContent = window.t('assistant.sources') || '参考来源';
        header.appendChild(title);
        var badge = document.createElement('span');
        badge.className = 'ai-citation-quality';
        badge.textContent = _citationQualityText(quality, citations.length);
        header.appendChild(badge);
        container.appendChild(header);

        var list = document.createElement('div');
        list.className = 'ai-citations-list';

        function _appendCitationItem(cite: RagCitation) {
            var item = document.createElement('div');
            item.className = 'ai-citation-item';
            item.setAttribute('data-file-path', cite.file_path || '');
            item.setAttribute('data-citation-kind', citationOriginKind(cite));

            var index = document.createElement('span');
            index.className = 'ai-citation-index';
            index.textContent = String(cite.index);
            item.appendChild(index);

            var info = document.createElement('div');
            info.className = 'ai-citation-info';

            var titleRow = document.createElement('div');
            titleRow.className = 'ai-citation-title-row';

            var name = document.createElement('span');
            name.className = 'ai-citation-name';
            name.textContent = cite.source_label || cite.file_name || cite.file_path || ('[' + cite.index + ']');
            titleRow.appendChild(name);

            var kindBadge = document.createElement('span');
            kindBadge.className = citationKindBadgeClass(cite);
            kindBadge.textContent = window.t ? window.t(citationBadgeKey(cite)) : '';
            titleRow.appendChild(kindBadge);
            if (cite.external_workspace && cite.kb_name) {
                var kbBadge = document.createElement('span');
                kbBadge.className = 'ai-citation-kb';
                kbBadge.textContent = cite.kb_name;
                kbBadge.title = window.t ? window.t('assistant.citationKbOrigin', { name: cite.kb_name }) : cite.kb_name;
                titleRow.appendChild(kbBadge);
            }
            info.appendChild(titleRow);

            if (cite.topic) {
                var topic = document.createElement('span');
                topic.className = 'ai-citation-topic';
                topic.textContent = cite.topic;
                info.appendChild(topic);
            }

            var lineHint = _citationLineHint(cite);
            if (lineHint) {
                var lineEl = document.createElement('span');
                lineEl.className = 'ai-citation-line';
                lineEl.textContent = lineHint;
                info.appendChild(lineEl);
                item.title = lineHint;
            }

            item.appendChild(info);

            item.addEventListener('click', function() {
                if (cite.url) {
                    window.open(cite.url, '_blank', 'noopener,noreferrer');
                } else if (!_openCitationObject(cite)) {
                    _openCitationNote(cite);
                }
            });

            list.appendChild(item);
        }

        var groups = groupCitationsByOrigin(citations);
        var showGroupHeaders = shouldShowCitationGroupHeaders(groups);
        groups.forEach(function(group) {
            if (showGroupHeaders) {
                var groupHeader = document.createElement('div');
                groupHeader.className = 'ai-citation-group-header';
                groupHeader.setAttribute('data-citation-kind', group.kind);
                groupHeader.textContent = window.t ? window.t(group.labelKey) : '';
                list.appendChild(groupHeader);
            }
            group.items.forEach(function(cite: RagCitation) {
                _appendCitationItem(cite);
            });
        });

        container.appendChild(list);
        bubble.appendChild(container);
    }

    return {
        init: init,
        handleEvent: handleEvent,
        rebuildIndex: rebuildIndex,
        toggle: toggle,
        toggleFocus: toggleFocus,
        close: function () { if (_panelVisible) toggle(); },
        ensureOpen: ensureOpen,
        ensurePageOpen: ensurePageOpen,
        closePage: closePage,
        ask: ask,
        askSelection: askSelection,
        isStreaming: function() { return _isStreaming; },
        resetConversation: resetConversation,
        renderHistoryMessages: renderHistoryMessages,
        showSystemNotice: addSystemMessage,
        focusInput: focusInput
    };
})();

function toggleAIPanel() {
    if (window.AIGate && !window.AIGate.guard('chat')) return;
    if (window.AssistantModule) window.AssistantModule.toggle();
}

function toggleAIFocus() {
    if (window.AIGate && !window.AIGate.guard('chat')) return;
    if (window.AssistantModule) window.AssistantModule.toggleFocus();
}

window.toggleAIPanel = toggleAIPanel;
window.toggleAIFocus = toggleAIFocus;

})();
