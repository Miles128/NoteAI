/**
 * chat-history.ts —— 对话列表 / 新对话 / 多对话存储前端编排。
 *
 * 持久化由 Python sidecar 的 chat_store（SQLite）负责；本模块只做：
 * - 当前会话 ID 与消息追加（chat_message_append 按队列串行）
 * - 对话列表加载、切换、重命名、删除
 * - 与 AssistantModule 协作渲染历史消息
 */
(function() {
    'use strict';

    var _currentConversationId: string | null = null;
    var _summaries: ChatConversationSummary[] = [];
    var _limit = 100;
    var _total = 0;
    var _listOpen = false;
    var _bindingsDone = false;
    var _loadToken = 0;
    var _currentOldestSeq: number | null = null;
    var _currentHasMore = false;
    var _loadingOlder = false;
    var _appendChain: Promise<void> = Promise.resolve();
    var _listError = '';

    function _tr(key: string, fallback: string, params?: Record<string, string | number>): string {
        var v = window.t ? window.t(key, params) : '';
        return (v && v !== key) ? v : fallback;
    }

    function _isBusy(): boolean {
        return !!(window.AssistantModule
            && typeof window.AssistantModule.isStreaming === 'function'
            && window.AssistantModule.isStreaming());
    }

    function _notifyBusy() {
        var msg = _tr('assistant.chatStreamingBusy', '正在回答中，请等待当前回答完成');
        if (window.updateStatus) window.updateStatus(msg);
    }

    function _makeConversationId(): string {
        var random = Math.random().toString(36).slice(2, 10);
        return 'chat_' + Date.now().toString(36) + '_' + random;
    }

    function ensureConversationId(): string {
        if (!_currentConversationId) _currentConversationId = _makeConversationId();
        return _currentConversationId;
    }

    function _updateCount() {
        var countEl = document.getElementById('ai-chat-history-count');
        if (countEl) countEl.textContent = String(_total != null ? _total : _summaries.length);
        var listBtn = document.getElementById('ai-chat-list-btn');
        if (listBtn) {
            listBtn.title = _tr('assistant.chatLimitHint', '最多保留 {count} 个对话', { count: _limit || 100 });
        }
    }

    function _formatTime(ts: number): string {
        if (!ts || !isFinite(ts)) return '';
        var diff = Math.max(0, Date.now() - ts);
        var minute = 60 * 1000;
        var hour = 60 * minute;
        var day = 24 * hour;
        if (diff < minute) return _tr('common.timeJustNow', '刚刚');
        if (diff < hour) return _tr('common.timeMinutesAgo', '{count} 分钟前', { count: Math.floor(diff / minute) });
        if (diff < day) return _tr('common.timeHoursAgo', '{count} 小时前', { count: Math.floor(diff / hour) });
        if (diff < 7 * day) return _tr('common.timeDaysAgo', '{count} 天前', { count: Math.floor(diff / day) });
        var d = new Date(ts);
        if (isNaN(d.getTime())) return '';
        return _tr('common.timeMonthDay', '{month} 月 {day} 日', { month: d.getMonth() + 1, day: d.getDate() });
    }

    function _renderList() {
        var itemsEl = document.getElementById('ai-chat-list-items');
        var metaEl = document.getElementById('ai-chat-list-meta');
        if (metaEl) {
            metaEl.textContent = _tr('assistant.chatListMeta', '{count}/{limit}', {
                count: _total != null ? _total : _summaries.length,
                limit: _limit || 100
            });
            metaEl.title = _tr('assistant.chatLimitHint', '最多保留 {count} 个对话', { count: _limit || 100 });
        }
        if (!itemsEl) return;
        var listEl: HTMLElement = itemsEl;
        listEl.innerHTML = '';

        if (_listError) {
            var errorEl = document.createElement('div');
            errorEl.className = 'ai-chat-list-empty';
            errorEl.textContent = _listError;
            listEl.appendChild(errorEl);
            return;
        }
        if (!_summaries.length) {
            var empty = document.createElement('div');
            empty.className = 'ai-chat-list-empty';
            empty.textContent = _tr('assistant.chatListEmpty', '暂无历史对话');
            listEl.appendChild(empty);
            return;
        }

        _summaries.forEach(function(summary) {
            var item = document.createElement('div');
            item.className = 'ai-chat-list-item';
            if (summary.id && summary.id === _currentConversationId) item.classList.add('is-active');
            if (summary.pinned) item.classList.add('is-pinned');

            var openBtn = document.createElement('button');
            openBtn.type = 'button';
            openBtn.className = 'ai-chat-list-item-open';
            openBtn.setAttribute('data-conversation-id', summary.id || '');

            var title = document.createElement('span');
            title.className = 'ai-chat-list-item-title';
            title.textContent = summary.title || _tr('assistant.newChat', '新对话');
            openBtn.appendChild(title);

            var meta = document.createElement('span');
            meta.className = 'ai-chat-list-item-meta';
            var timeText = _formatTime(summary.updated_at || summary.created_at || 0);
            var countText = _tr('assistant.chatListMessages', '{count} 条消息', { count: summary.message_count || 0 });
            meta.textContent = [timeText, countText].filter(Boolean).join(' · ');
            openBtn.appendChild(meta);

            if (summary.preview) {
                var preview = document.createElement('span');
                preview.className = 'ai-chat-list-item-preview';
                preview.textContent = summary.preview;
                openBtn.appendChild(preview);
            }
            openBtn.addEventListener('click', function() {
                if (summary.id) _openConversation(summary.id);
            });
            item.appendChild(openBtn);

            var actions = document.createElement('div');
            actions.className = 'ai-chat-list-item-actions';

            var pinBtn = document.createElement('button');
            pinBtn.type = 'button';
            pinBtn.className = 'ai-chat-list-item-action ai-chat-list-item-pin' + (summary.pinned ? ' is-pinned' : '');
            pinBtn.title = summary.pinned
                ? _tr('assistant.chatListUnpin', '取消置顶')
                : _tr('assistant.chatListPin', '置顶对话（不参与 100 条自动清理）');
            pinBtn.setAttribute('aria-label', pinBtn.title);
            pinBtn.setAttribute('aria-pressed', summary.pinned ? 'true' : 'false');
            pinBtn.innerHTML = '<svg viewBox="0 0 24 24" width="13" height="13" fill="' + (summary.pinned ? 'currentColor' : 'none') + '" stroke="currentColor" stroke-width="2" stroke-linecap="round" stroke-linejoin="round"><path d="M12 17v5"></path><path d="M9 10.76a2 2 0 0 1-1.11 1.79l-1.78.9A2 2 0 0 0 5 15.24V16a1 1 0 0 0 1 1h12a1 1 0 0 0 1-1v-.76a2 2 0 0 0-1.11-1.79l-1.78-.9A2 2 0 0 1 15 10.76V7a1 1 0 0 1 1-1 2 2 0 0 0 0-4H8a2 2 0 0 0 0 4 1 1 0 0 1 1 1z"></path></svg>';
            pinBtn.addEventListener('click', function(e) {
                e.stopPropagation();
                _togglePinConversation(summary);
            });
            actions.appendChild(pinBtn);

            var renameBtn = document.createElement('button');
            renameBtn.type = 'button';
            renameBtn.className = 'ai-chat-list-item-action';
            renameBtn.title = _tr('assistant.chatListRename', '重命名对话');
            renameBtn.setAttribute('aria-label', renameBtn.title);
            renameBtn.innerHTML = '<svg viewBox="0 0 24 24" width="13" height="13" fill="none" stroke="currentColor" stroke-width="2" stroke-linecap="round" stroke-linejoin="round"><path d="M12 20h9"></path><path d="M16.5 3.5a2.12 2.12 0 0 1 3 3L7 19l-4 1 1-4Z"></path></svg>';
            renameBtn.addEventListener('click', function(e) {
                e.stopPropagation();
                _renameConversation(summary);
            });
            actions.appendChild(renameBtn);

            var deleteBtn = document.createElement('button');
            deleteBtn.type = 'button';
            deleteBtn.className = 'ai-chat-list-item-action ai-chat-list-item-delete';
            deleteBtn.title = _tr('assistant.chatListDelete', '删除对话');
            deleteBtn.setAttribute('aria-label', deleteBtn.title);
            deleteBtn.innerHTML = '<svg viewBox="0 0 24 24" width="13" height="13" fill="none" stroke="currentColor" stroke-width="2" stroke-linecap="round" stroke-linejoin="round"><polyline points="3 6 5 6 21 6"></polyline><path d="M19 6l-1 14a2 2 0 0 1-2 2H8a2 2 0 0 1-2-2L5 6"></path><path d="M10 11v6"></path><path d="M14 11v6"></path><path d="M9 6V4a1 1 0 0 1 1-1h4a1 1 0 0 1 1 1v2"></path></svg>';
            deleteBtn.addEventListener('click', function(e) {
                e.stopPropagation();
                _deleteConversation(summary);
            });
            actions.appendChild(deleteBtn);
            item.appendChild(actions);
            listEl.appendChild(item);
        });
    }

    function refreshList(): Promise<void> {
        if (!window.api || !window.api.chatConversationList) return Promise.resolve();
        return window.api.chatConversationList({ limit: 0, offset: 0 }).then(function(res) {
            if (!res || res.success === false) {
                _listError = _tr('assistant.chatListLoadFailed', '加载对话列表失败: {message}', {
                    message: (res && res.message) || window.t('common.unknownError')
                });
                _summaries = [];
                _total = 0;
                _updateCount();
                _renderList();
                return;
            }
            _listError = '';
            _summaries = Array.isArray(res.conversations) ? res.conversations : [];
            var limit = Number(res.limit);
            if (limit > 0) _limit = limit;
            _total = typeof res.total === 'number' ? res.total : _summaries.length;
            _updateCount();
            _renderList();
        }).catch(function(err) {
            console.warn('[ChatHistory] list conversations error:', err);
            _listError = _tr('assistant.chatListLoadFailed', '加载对话列表失败: {message}', {
                message: (err && err.message) || String(err || '')
            });
            _summaries = [];
            _total = 0;
            _updateCount();
            _renderList();
        });
    }

    function _upsertSummary(summary: ChatConversationSummary | undefined) {
        if (!summary || !summary.id) return;
        var found = false;
        _summaries = _summaries.map(function(item) {
            if (item.id === summary.id) {
                found = true;
                return summary;
            }
            return item;
        });
        if (!found) _summaries.push(summary);
        _summaries.sort(function(a, b) {
            return ((b.pinned ? 1 : 0) - (a.pinned ? 1 : 0))
                || ((b.updated_at || 0) - (a.updated_at || 0));
        });
        if (_summaries.length > _limit) _summaries = _summaries.slice(0, _limit);
        _total = _summaries.length;
        _updateCount();
        if (_listOpen) _renderList();
    }

    function _enqueueAppend(payload: Record<string, unknown>): Promise<void> {
        _appendChain = _appendChain.then(function() {
            if (!window.api || !window.api.chatMessageAppend) return;
            return window.api.chatMessageAppend(payload).then(function(res) {
                if (!res || res.success === false) {
                    console.warn('[ChatHistory] append message failed:', res && res.message);
                    return;
                }
                if (res.pruned > 0) {
                    // 超限淘汰后后台可能少了一条旧对话，刷新列表保持一致
                    refreshList();
                }
                var summary = res.conversation as ChatConversationSummary | undefined;
                if (summary) _upsertSummary(summary);
            }).catch(function(err) {
                console.warn('[ChatHistory] append message error:', err);
            });
        });
        return _appendChain;
    }

    function onUserMessage(content: string): string {
        var conversationId = ensureConversationId();
        _enqueueAppend({
            conversation_id: conversationId,
            role: 'user',
            content: content
        });
        return conversationId;
    }

    function onAssistantMessage(content: string, extras?: {
        citations?: RagCitation[];
        citation_quality?: RagCitationQuality;
        suggestions?: string[];
        trace_id?: string;
    }) {
        var conversationId = ensureConversationId();
        var payload: Record<string, unknown> = {
            conversation_id: conversationId,
            role: 'assistant',
            content: content
        };
        if (extras) {
            if (extras.citations && extras.citations.length) payload.citations = extras.citations;
            if (extras.citation_quality) payload.citation_quality = extras.citation_quality;
            if (extras.suggestions && extras.suggestions.length) payload.suggestions = extras.suggestions;
            if (extras.trace_id) payload.trace_id = extras.trace_id;
        }
        _enqueueAppend(payload);
    }

    function _renameConversation(summary: ChatConversationSummary) {
        if (!summary.id || !window.api || !window.api.chatConversationRename) return;
        var currentTitle = summary.title || '';
        var nextTitle = window.prompt(_tr('assistant.chatListRenamePrompt', '输入新的对话标题'), currentTitle);
        if (nextTitle == null) return;
        nextTitle = String(nextTitle).trim();
        if (!nextTitle || nextTitle === currentTitle) return;
        window.api.chatConversationRename(summary.id, nextTitle).then(function(res) {
            if (!res || res.success === false) {
                var failMsg = (res && res.message) || window.t('common.unknownError');
                if (window.updateStatus) {
                    window.updateStatus(_tr('assistant.chatListRenameFailed', '重命名失败: {message}', { message: failMsg }));
                }
                return;
            }
            if (res.conversation) _upsertSummary(res.conversation as ChatConversationSummary);
        }).catch(function(err) {
            var failMsg = (err && err.message) || String(err || '');
            if (window.updateStatus) {
                window.updateStatus(_tr('assistant.chatListRenameFailed', '重命名失败: {message}', { message: failMsg }));
            }
        });
    }

    function _togglePinConversation(summary: ChatConversationSummary) {
        if (!summary.id || !window.api || !window.api.chatConversationPin) return;
        var nextPinned = !summary.pinned;
        window.api.chatConversationPin(summary.id, nextPinned).then(function(res) {
            if (!res || res.success === false) {
                var failMsg = (res && res.message) || window.t('common.unknownError');
                if (window.updateStatus) {
                    window.updateStatus(_tr('assistant.chatListPinFailed', '更新置顶失败: {message}', { message: failMsg }));
                }
                return;
            }
            if (res.conversation) _upsertSummary(res.conversation as ChatConversationSummary);
            else refreshList();
        }).catch(function(err) {
            var failMsg = (err && err.message) || String(err || '');
            if (window.updateStatus) {
                window.updateStatus(_tr('assistant.chatListPinFailed', '更新置顶失败: {message}', { message: failMsg }));
            }
        });
    }

    function _deleteConversation(summary: ChatConversationSummary) {
        if (_isBusy()) {
            _notifyBusy();
            return;
        }
        if (!summary.id || !window.api || !window.api.chatConversationDelete) return;
        var id = summary.id;
        var doDelete = function(confirmed: boolean) {
            if (!confirmed) return;
            window.api.chatConversationDelete(id).then(function(res) {
                if (!res || res.success === false) {
                    var failMsg = (res && res.message) || window.t('common.unknownError');
                    if (window.updateStatus) {
                        window.updateStatus(_tr('assistant.chatListDeleteFailed', '删除对话失败: {message}', { message: failMsg }));
                    }
                    return;
                }
                _summaries = _summaries.filter(function(item) {
                    return item.id !== id;
                });
                _total = _summaries.length;
                _updateCount();
                if (_listOpen) _renderList();
                if (_currentConversationId === id) {
                    _loadToken += 1;
                    _currentConversationId = null;
                    _currentOldestSeq = null;
                    _currentHasMore = false;
                    if (window.AssistantModule && typeof window.AssistantModule.resetConversation === 'function') {
                        window.AssistantModule.resetConversation();
                    }
                }
            }).catch(function(err) {
                var failMsg = (err && err.message) || String(err || '');
                if (window.updateStatus) {
                    window.updateStatus(_tr('assistant.chatListDeleteFailed', '删除对话失败: {message}', { message: failMsg }));
                }
            });
        };
        var confirmMsg = _tr('assistant.chatListDeleteConfirm', '确认删除该对话？此操作不可恢复。');
        if (typeof window._customConfirm === 'function') {
            window._customConfirm(confirmMsg).then(doDelete).catch(function() { /* cancelled */ });
        } else if (window.confirm(confirmMsg)) {
            doDelete(true);
        }
    }

    function _setListOpen(open: boolean) {
        _listOpen = !!open;
        var panel = document.getElementById('ai-chat-list-panel');
        if (panel) panel.hidden = !_listOpen;
        var btn = document.getElementById('ai-chat-list-btn');
        if (btn) {
            btn.classList.toggle('is-active', _listOpen);
            btn.setAttribute('aria-expanded', _listOpen ? 'true' : 'false');
        }
        if (_listOpen) {
            _renderList();
            refreshList();
        }
    }

    function _renderLoadOlderButton() {
        var container = document.getElementById('ai-panel-messages');
        if (!container) return;
        var existing = container.querySelector('.ai-chat-load-older');
        if (existing) existing.remove();
        if (!_currentHasMore || _currentOldestSeq == null) return;
        var btn = document.createElement('button');
        btn.type = 'button';
        btn.className = 'ai-chat-load-older';
        btn.textContent = _tr('assistant.chatLoadOlder', '加载更早消息');
        btn.addEventListener('click', function() {
            loadOlderMessages();
        });
        container.insertBefore(btn, container.firstChild);
    }

    function _openConversation(id: string) {
        if (_isBusy()) {
            _notifyBusy();
            return;
        }
        if (!id || !window.api || !window.api.chatConversationGet) return;
        var token = ++_loadToken;
        _setListOpen(false);
        _currentOldestSeq = null;
        _currentHasMore = false;
        if (window.AssistantModule) {
            window.AssistantModule.resetConversation();
            if (typeof window.AssistantModule.showSystemNotice === 'function') {
                window.AssistantModule.showSystemNotice(_tr('assistant.chatLoading', '正在加载对话…'));
            }
        }
        window.api.chatConversationGet(id, { limit: 200 }).then(function(res) {
            if (token !== _loadToken) return;
            if (!res || res.success === false || !res.conversation) {
                throw new Error((res && res.message) || window.t('common.unknownError'));
            }
            _currentConversationId = res.conversation.id || id;
            _currentOldestSeq = res.oldest_seq != null ? Number(res.oldest_seq) : null;
            _currentHasMore = !!res.has_more;
            if (window.AssistantModule) {
                window.AssistantModule.resetConversation();
                window.AssistantModule.renderHistoryMessages(res.messages || []);
            }
            _renderLoadOlderButton();
        }).catch(function(err) {
            if (token !== _loadToken) return;
            _currentConversationId = null;
            if (window.AssistantModule) {
                window.AssistantModule.resetConversation();
                if (typeof window.AssistantModule.showSystemNotice === 'function') {
                    var msg = (err && err.message) || String(err || window.t('common.unknownError'));
                    window.AssistantModule.showSystemNotice(
                        _tr('assistant.chatLoadFailed', '加载对话失败: {message}', { message: msg })
                    );
                }
            }
        });
    }

    function loadOlderMessages(): Promise<void> {
        if (_loadingOlder || _isBusy()) {
            if (_isBusy()) _notifyBusy();
            return Promise.resolve();
        }
        if (!_currentConversationId || _currentOldestSeq == null || !window.api || !window.api.chatConversationGet) {
            return Promise.resolve();
        }
        _loadingOlder = true;
        var token = _loadToken;
        var id = _currentConversationId;
        var beforeSeq = _currentOldestSeq;
        var btn = document.querySelector('.ai-chat-load-older') as HTMLButtonElement | null;
        if (btn) btn.disabled = true;
        var sc = document.querySelector('#inspector-content-ai .ai-panel-body') as HTMLElement | null;
        var prevHeight = sc ? sc.scrollHeight : 0;
        var prevTop = sc ? sc.scrollTop : 0;

        return window.api.chatConversationGet(id, { limit: 200, before_seq: beforeSeq }).then(function(res) {
            if (token !== _loadToken) return;
            if (!res || res.success === false) {
                throw new Error((res && res.message) || window.t('common.unknownError'));
            }
            var existing = document.querySelector('.ai-chat-load-older');
            if (existing) existing.remove();
            if (window.AssistantModule && typeof window.AssistantModule.renderHistoryMessages === 'function') {
                window.AssistantModule.renderHistoryMessages(res.messages || [], { prepend: true });
            }
            if (res.oldest_seq != null) _currentOldestSeq = Number(res.oldest_seq);
            _currentHasMore = !!res.has_more;
            _renderLoadOlderButton();
            if (sc) sc.scrollTop = prevTop + (sc.scrollHeight - prevHeight);
        }).catch(function(err) {
            if (token !== _loadToken) return;
            if (window.updateStatus) {
                var msg = (err && err.message) || String(err || window.t('common.unknownError'));
                window.updateStatus(_tr('assistant.chatLoadOlderFailed', '加载更早消息失败: {message}', { message: msg }));
            }
            _renderLoadOlderButton();
        }).finally(function() {
            _loadingOlder = false;
        });
    }

    function startNewConversation() {
        if (_isBusy()) {
            _notifyBusy();
            return;
        }
        _loadToken += 1;
        _currentConversationId = null;
        _currentOldestSeq = null;
        _currentHasMore = false;
        _setListOpen(false);
        if (window.AssistantModule) {
            window.AssistantModule.resetConversation();
            if (typeof window.AssistantModule.focusInput === 'function') {
                window.AssistantModule.focusInput();
            }
        }
    }

    function init() {
        if (_bindingsDone) return;
        _bindingsDone = true;

        var newBtn = document.getElementById('ai-new-chat-btn');
        if (newBtn) {
            newBtn.addEventListener('click', function() {
                startNewConversation();
            });
        }
        var listBtn = document.getElementById('ai-chat-list-btn');
        if (listBtn) {
            listBtn.addEventListener('click', function() {
                _setListOpen(!_listOpen);
            });
        }
        var closeBtn = document.getElementById('ai-chat-list-close-btn');
        if (closeBtn) {
            closeBtn.addEventListener('click', function() {
                _setListOpen(false);
            });
        }
        document.addEventListener('keydown', function(e) {
            if (e.key === 'Escape' && _listOpen) {
                _setListOpen(false);
                if (typeof e.stopImmediatePropagation === 'function') e.stopImmediatePropagation();
            }
        });
        document.addEventListener('localechange', function() {
            _updateCount();
            if (_listOpen) _renderList();
            if (_currentConversationId) _renderLoadOlderButton();
        });
        window.addEventListener('noteai:workspace-changed', function() {
            _loadToken += 1;
            _currentConversationId = null;
            _currentOldestSeq = null;
            _currentHasMore = false;
            _summaries = [];
            _total = 0;
            _limit = 100;
            _listError = '';
            _setListOpen(false);
            _updateCount();
            _renderList();
            if (!_isBusy() && window.AssistantModule) {
                window.AssistantModule.resetConversation();
            }
            refreshList();
        });
    }

    window.ChatHistoryModule = {
        init: init,
        refreshList: refreshList,
        onUserMessage: onUserMessage,
        onAssistantMessage: onAssistantMessage,
        ensureConversationId: ensureConversationId,
        getCurrentConversationId: function() { return _currentConversationId; },
        startNewConversation: startNewConversation,
        loadOlderMessages: loadOlderMessages,
        isListOpen: function() { return _listOpen; }
    };
})();
