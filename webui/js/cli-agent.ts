/**
 * CLI Agent Module (前端)
 *
 * 在 Inspector 的独立 CLI Tab 中集成第三方 CLI agent（Claude Code / OpenCode / Codex / Gemini）。
 * 与 RAG 助手的问答完全分离：AI Tab 只走内置 RAG，CLI Tab 只走外部 CLI agent。
 */
(function() {
    'use strict';

    var _availableAgents: CliAgentInfo[] = [];
    var _selectedAgent: string | null = null;
    var _savedCliAgentId = '';
    var _isRunning = false;
    var _bindingsDone = false;
    var _streamContentEl: HTMLElement | null = null;
    var _streamRawText = '';
    var _streamMsg: HTMLElement | null = null;
    var _lineBuffer = '';
    var _toolCards: Record<string, HTMLDetailsElement> = {};
    var _toolCtx: Record<string, CliToolEventPayload> = {};
    var _workflowDetails: HTMLElement | null = null;
    var _workflowCount = 0;
    var _workflowLatestText = '';
    var _reasoningDetails: HTMLDetailsElement | null = null;
    var _reasoningCount = 0;
    var _finalDetails: HTMLDetailsElement | null = null;
    var _toolsDetails: HTMLDetailsElement | null = null;
    var _toolCount = 0;
    var _timeoutNoticeEl: HTMLElement | null = null;
    var _sessionActive = false;
    var _sendBtnDefaultHtml = '';

    var _SEND_ICON = '<svg viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2" stroke-linecap="round" stroke-linejoin="round"><line x1="22" y1="2" x2="11" y2="13"></line><polygon points="22 2 15 22 11 13 2 9 22 2"></polygon></svg>';
    var _STOP_ICON = '<svg viewBox="0 0 24 24" fill="currentColor" stroke="none"><rect x="6" y="6" width="12" height="12" rx="1"></rect></svg>';

    /** CliToolSummary 的必选消费面（模块未加载时退回空实现） */
    type ToolSummaryApi = NonNullable<Window['CliToolSummary']>;

    function _summary(): ToolSummaryApi {
        return (window.CliToolSummary || {}) as ToolSummaryApi;
    }

    function _stripAnsi(text: unknown) {
        if (!text) return '';
        return String(text)
            .replace(/\x1B(?:[@-Z\\-_]|\[[0-?]*[ -/]*[@-~])/g, '')
            .replace(/\x9B[0-?]*[ -/]*[@-~]/g, '')
            .replace(/\[(?:\d{1,3}(?:;\d{1,3})*)?m/g, '');
    }

    function _isOpenCodeWorkflowLine(trimmed: string) {
        if (!trimmed || _selectedAgent !== 'opencode') return false;
        if (/^>\s/.test(trimmed)) return true;
        if (/^[⚙✱✗→•✓]/.test(trimmed)) return true;
        if (/^noteai-vault_/i.test(trimmed)) return true;
        if (/^\$\s/.test(trimmed)) return true;
        if (/\b(Explore Agent|General Agent|Build Agent)\b/.test(trimmed)) return true;
        if (/^Error:/i.test(trimmed)) return true;
        if (/^Glob "/i.test(trimmed)) return true;
        if (/^\d+ matches?$/.test(trimmed)) return true;
        if (/^Read .+ failed$/i.test(trimmed)) return true;
        return false;
    }

    function _updateSessionBadge() {
        var badge = document.getElementById('cli-session-badge');
        if (!badge) return;
        if (_sessionActive && _selectedAgent) {
            badge.textContent = window.t ? window.t('cliAgent.sessionContinue') : '续聊中';
            badge.hidden = false;
        } else {
            badge.hidden = true;
        }
    }

    function startNewCliSession() {
        if (!_selectedAgent || !window.api || !window.api.clearCliAgentSession) {
            return Promise.resolve({ success: false });
        }
        return window.api.clearCliAgentSession(_selectedAgent).then(function(result) {
            _sessionActive = false;
            _updateSessionBadge();
            if (result && result.success && window.ToastModule && window.ToastModule.show) {
                window.ToastModule.show(
                    window.t ? window.t('cliAgent.newSessionDone') : '已开始新对话',
                    'info'
                );
            }
            return result;
        });
    }

    function _truncateText(text: string, maxLen: number) {
        var s = String(text || '').trim();
        if (s.length <= maxLen) return s;
        return s.slice(0, maxLen - 1) + '…';
    }

    function _workflowStatusLabel() {
        if (_workflowCount > 0) {
            return (window.t ? window.t('cliAgent.workflowRunning') : '运行中') +
                ' · ' + (window.t ? window.t('cliAgent.workflowStepsShort', { count: _workflowCount }) : (_workflowCount + ' 步'));
        }
        return window.t ? window.t('cliAgent.workflowRunning') : '运行中';
    }

    function _updateWorkflowSummary() {
        if (!_reasoningDetails || !_reasoningDetails.isConnected) return;
        var meta = _reasoningDetails.querySelector('.cli-answer-first-meta');
        if (meta) meta.textContent = (_workflowCount + _reasoningCount) + ' steps • ' + _toolCount + ' tool calls';
        if (_toolsDetails) {
            var toolsMeta = _toolsDetails.querySelector('.cli-answer-first-meta');
            if (toolsMeta) toolsMeta.textContent = (_workflowCount + _reasoningCount) + ' steps • ' + _toolCount + ' tool calls';
        }
    }

    function _buildAnswerFirstGroup(title: string, open: boolean, className: string) {
        var details = document.createElement('details');
        details.className = 'cli-answer-first-card ' + className;
        details.open = !!open;
        var summary = document.createElement('summary');
        summary.className = 'cli-answer-first-summary';
        var heading = document.createElement('span');
        heading.className = 'cli-answer-first-title';
        heading.textContent = title;
        summary.appendChild(heading);
        if (!open) {
            var meta = document.createElement('span');
            meta.className = 'cli-answer-first-meta';
            meta.textContent = '0 steps • 0 tool calls';
            summary.appendChild(meta);
        }
        details.appendChild(summary);
        var body = document.createElement('div');
        body.className = 'cli-answer-first-body';
        details.appendChild(body);
        return details;
    }

    function _ensureAnswerFirstShell() {
        var container = _ensureStreamContainer();
        if (!container) return null;
        if (_finalDetails && _finalDetails.isConnected) return container;
        _finalDetails = _buildAnswerFirstGroup('Final', true, 'cli-final-card');
        _reasoningDetails = _buildAnswerFirstGroup('Reasoning', false, 'cli-reasoning-card');
        _toolsDetails = _buildAnswerFirstGroup('Tools', false, 'cli-tools-card');
        container.appendChild(_finalDetails);
        container.appendChild(_reasoningDetails);
        container.appendChild(_toolsDetails);
        return container;
    }

    function _ensureWorkflowDetails() {
        var container = _ensureAnswerFirstShell();
        if (!container) return null;
        if (_workflowDetails && _workflowDetails.isConnected) {
            return _workflowDetails;
        }

        _workflowDetails = document.createElement('div');
        _workflowDetails.className = 'cli-workflow-block cli-workflow-activity is-running';
        var body = document.createElement('div');
        body.className = 'cli-workflow-steps';
        _workflowDetails.appendChild(body);
        _reasoningDetails!.querySelector('.cli-answer-first-body')!.appendChild(_workflowDetails);
        return _workflowDetails;
    }

    function _showRunningWorkflow() {
        _ensureWorkflowDetails();
        _updateWorkflowSummary();
    }

    function _appendWorkflowStep(text: string) {
        var details = _ensureWorkflowDetails();
        if (!details) return;

        _workflowCount += 1;
        _workflowLatestText = text;
        var body = details.querySelector('.cli-workflow-steps');
        if (!body) return;

        var step = document.createElement('div');
        step.className = 'cli-workflow-step';
        if (/^✗|^Error:/i.test(text)) {
            step.classList.add('is-error');
        } else if (/^✓/.test(text)) {
            step.classList.add('is-done');
        }
        step.textContent = text;
        body.appendChild(step);
        body.scrollTop = body.scrollHeight;

        details.classList.add('is-running');
        details.classList.remove('is-done');
        _updateWorkflowSummary();
        _scrollCliMessages();
    }

    function _finalizeWorkflow() {
        if (!_workflowDetails || !_workflowDetails.isConnected) return;
        _workflowDetails.classList.remove('is-running');
        _workflowDetails.classList.add('is-done');
        _updateWorkflowSummary();
    }

    function _appendReasoningStep(text: string) {
        var container = _ensureAnswerFirstShell();
        if (!container) return;
        var reasoningSteps = _reasoningDetails!.querySelector('.cli-process-steps');
        if (!reasoningSteps) {
            var body = document.createElement('div');
            body.className = 'cli-process-steps';
            _reasoningDetails!.querySelector('.cli-answer-first-body')!.appendChild(body);
            reasoningSteps = body;
        }
        _reasoningCount += 1;
        var step = document.createElement('div');
        step.className = 'cli-process-step';
        step.textContent = text.replace(/^\[(?:thinking|reasoning)\]\s*/i, '').replace(/^(?:thinking|reasoning):\s*/i, '');
        reasoningSteps.appendChild(step);
        _updateWorkflowSummary();
    }

    function _finalizeReasoning() {
        if (!_reasoningDetails || !_reasoningDetails.isConnected) return;
        _reasoningDetails.classList.remove('is-running');
        _reasoningDetails.classList.add('is-done');
        _updateWorkflowSummary();
    }

    function _ensureTimeoutNotice() {
        var body = document.querySelector('#inspector-chat-cli .ai-panel-body');
        if (!body) return null;
        if (_timeoutNoticeEl && _timeoutNoticeEl.isConnected) {
            return _timeoutNoticeEl;
        }
        _timeoutNoticeEl = document.createElement('div');
        _timeoutNoticeEl.className = 'cli-timeout-notice';
        _timeoutNoticeEl.hidden = true;
        body.insertBefore(_timeoutNoticeEl, body.firstChild);
        return _timeoutNoticeEl;
    }

    function _showTimeoutNotice(payload: CliAgentEvent) {
        var notice = _ensureTimeoutNotice();
        if (!notice) return;
        var seconds = payload.seconds || 0;
        var key = payload.kind === 'idle' ? 'cliAgent.timeoutWarningIdle' : 'cliAgent.timeoutWarningTotal';
        var fallback = payload.kind === 'idle'
            ? ('已超过 ' + seconds + ' 秒无新输出，Agent 可能仍在处理。可随时点击停止。')
            : ('任务已运行超过 ' + seconds + ' 秒，仍在继续。可随时点击停止。');
        notice.textContent = window.t ? window.t(key, { seconds: seconds }) : fallback;
        notice.hidden = false;
    }

    function _hideTimeoutNotice() {
        if (_timeoutNoticeEl) {
            _timeoutNoticeEl.hidden = true;
            _timeoutNoticeEl.textContent = '';
        }
    }

    function _filterCliOutput(content: string) {
        if (!content) return '';
        var trimmed = content.trim();
        if (!trimmed) return '';

        if (_isOpenCodeWorkflowLine(trimmed)) return '';
        if (/^\$\s/.test(trimmed)) return '';
        if (/^\[thinking\]/i.test(trimmed)) return '';
        if (/^\[tool:/i.test(trimmed)) return '';
        if (/^\[tool result\]/i.test(trimmed)) return '';
        if (/^Ignoring --/i.test(trimmed)) return '';
        if (/^Error:/i.test(trimmed)) return '';

        if (trimmed.charAt(0) === '{') {
            try {
                var parsed = JSON.parse(trimmed);
                if (!parsed) return '';
                if (parsed.type === 'system' || parsed.type === 'user') return '';
                if (parsed.type === 'tool_use' || parsed.type === 'tool_result') return '';
                if (parsed.tool_use || parsed.tool_result) return '';
                if (parsed.message && parsed.message.content) return '';
            } catch (_e) {
                if (/"type"\s*:\s*"(system|user|tool_use|tool_result|assistant|stream_event)"/.test(trimmed)) return '';
            }
        }
        return content;
    }

    /** CLI 输出里 JSON 行的结构（只声明用到的字段） */
    interface RawToolBlock {
        type?: string;
        id?: string;
        name?: string;
        input?: CliToolInput;
        tool_use_id?: string;
        is_error?: boolean;
        content?: unknown;
    }

    interface RawToolLine extends RawToolBlock {
        tool?: string;
        result?: unknown;
        message?: { content?: RawToolBlock[] };
    }

    function _tryParseToolLine(line: string): CliToolEventPayload | null {
        var trimmed = (line || '').trim();
        if (!trimmed || trimmed.charAt(0) !== '{') return null;
        var obj: RawToolLine;
        try { obj = JSON.parse(trimmed) as RawToolLine; } catch (_e) { return null; }
        if (!obj || typeof obj !== 'object') return null;

        if (obj.type === 'tool_use' || (obj.name && obj.input && !obj.type)) {
            return {
                phase: 'start',
                tool_id: obj.id || obj.tool_use_id || '',
                tool: obj.name || obj.tool,
                input: obj.input || {}
            };
        }
        if (obj.type === 'tool_result') {
            return {
                phase: 'done',
                tool_id: obj.tool_use_id || obj.id || '',
                tool: obj.name || obj.tool,
                input: obj.input || {},
                success: !obj.is_error,
                result: obj.content || obj.result || ''
            };
        }
        if (obj.type === 'assistant' && obj.message && obj.message.content) {
            var blocks = obj.message.content;
            for (var i = 0; i < blocks.length; i++) {
                if (blocks[i] && blocks[i].type === 'tool_use') {
                    return {
                        phase: 'start',
                        tool_id: blocks[i].id || '',
                        tool: blocks[i].name,
                        input: blocks[i].input || {}
                    };
                }
            }
        }
        if (obj.type === 'user' && obj.message && obj.message.content) {
            var ublocks = obj.message.content;
            for (var j = 0; j < ublocks.length; j++) {
                if (ublocks[j] && ublocks[j].type === 'tool_result') {
                    return {
                        phase: 'done',
                        tool_id: ublocks[j].tool_use_id || '',
                        success: !ublocks[j].is_error,
                        result: ublocks[j].content || ''
                    };
                }
            }
        }
        return null;
    }

    function _toolCardKey(payload: CliToolEventPayload) {
        return payload.tool_id || ((payload.tool || 'tool') + ':' + (payload.phase || 'start'));
    }

    function _buildToolCard(payload: CliToolEventPayload): HTMLDetailsElement {
        var sum = _summary();
        var toolName = payload.tool || 'tool';
        var isDone = payload.phase === 'done';
        var callText = isDone
            ? sum.describeCall(toolName, payload.input)
            : sum.describeRunning(toolName, payload.input);
        var detailText = isDone
            ? sum.describeResult(toolName, payload.input, payload.result, payload.success !== false)
            : sum.describeCall(toolName, payload.input);

        var details = document.createElement('details');
        details.className = 'cli-process-block cli-tool-activity' + (isDone ? ' is-done' : ' is-running');
        if (!isDone) details.open = false;

        var summary = document.createElement('summary');
        summary.className = 'cli-process-summary cli-tool-summary';
        summary.textContent = callText;
        details.appendChild(summary);

        var body = document.createElement('div');
        body.className = 'cli-tool-detail';
        body.textContent = detailText;
        details.appendChild(body);

        return details;
    }

    function _updateToolCard(card: HTMLDetailsElement, payload: CliToolEventPayload) {
        var sum = _summary();
        var toolName = payload.tool || card.dataset.tool || 'tool';
        var summaryEl = card.querySelector('.cli-tool-summary');
        var bodyEl = card.querySelector('.cli-tool-detail');
        card.classList.remove('is-running');
        card.classList.add('is-done');
        card.open = false;
        if (summaryEl) {
            summaryEl.textContent = sum.describeCall(toolName, payload.input);
        }
        if (bodyEl) {
            bodyEl.textContent = sum.describeResult(
                toolName,
                payload.input,
                payload.result,
                payload.success !== false
            );
        }
    }

    function _upsertToolCard(payload: CliToolEventPayload) {
        if (!payload || !payload.phase) return;
        var container = _ensureAnswerFirstShell();
        if (!container) return;
        var toolsBody = _toolsDetails!.querySelector('.cli-answer-first-body');

        var key = _toolCardKey(payload);
        if (payload.phase === 'start') {
            if (payload.tool_id) {
                _toolCtx[payload.tool_id] = {
                    tool: payload.tool,
                    input: payload.input || {}
                };
            }
            var existing = payload.tool_id ? _toolCards[payload.tool_id] : null;
            if (existing && existing.isConnected) {
                if (payload.input_ready) {
                    var sumEl = existing.querySelector('.cli-tool-summary');
                    if (sumEl) {
                        sumEl.textContent = _summary().describeRunning(payload.tool || 'tool', payload.input);
                    }
                }
                return;
            }
            var card = _buildToolCard(payload);
            card.dataset.tool = payload.tool || '';
            card.dataset.toolId = payload.tool_id || key;
            _toolCards[key] = card;
            if (payload.tool_id) {
                _toolCards[payload.tool_id] = card;
            }
            toolsBody!.appendChild(card);
            _toolCount += 1;
            _updateWorkflowSummary();
            var toolsMeta = _toolsDetails!.querySelector('.cli-answer-first-meta');
            if (toolsMeta) toolsMeta.textContent = (_workflowCount + _reasoningCount) + ' steps • ' + _toolCount + ' tool calls';
            _streamContentEl = null;
            _scrollCliMessages();
            return;
        }

        if (payload.phase === 'done') {
            var cardDone = (payload.tool_id && _toolCards[payload.tool_id]) || _toolCards[key];
            if (!payload.tool && payload.tool_id && _toolCtx[payload.tool_id]) {
                payload.tool = _toolCtx[payload.tool_id].tool;
            }
            if (!payload.input && payload.tool_id && _toolCtx[payload.tool_id]) {
                payload.input = _toolCtx[payload.tool_id].input;
            }
            if (!payload.tool && cardDone && cardDone.dataset.tool) {
                payload.tool = cardDone.dataset.tool;
            }
            if (cardDone && cardDone.isConnected) {
                _updateToolCard(cardDone, payload);
            } else {
                var doneCard = _buildToolCard(payload);
                doneCard.dataset.tool = payload.tool || '';
                _toolCards[key] = doneCard;
                toolsBody!.appendChild(doneCard);
                _toolCount += 1;
                _updateWorkflowSummary();
                var doneMeta = _toolsDetails!.querySelector('.cli-answer-first-meta');
                if (doneMeta) doneMeta.textContent = (_workflowCount + _reasoningCount) + ' steps • ' + _toolCount + ' tool calls';
                _streamContentEl = null;
            }
            _scrollCliMessages();
        }
    }

    function _renderMarkdownHtml(text: string) {
        if (!text) return '';
        if (window.EditorModule && window.EditorModule.renderMarkdownPreview) {
            return window.EditorModule.renderMarkdownPreview(text);
        }
        return '<pre>' + _escapeHtml(text) + '</pre>';
    }

    function _setCliMarkdown(contentEl: HTMLElement | null, text: string) {
        if (!contentEl) return;
        contentEl.classList.add('ai-msg-content', 'ai-msg-md', 'preview-content');
        contentEl.innerHTML = _renderMarkdownHtml(text);
    }

    function _scrollCliMessages() {
        var sc = document.querySelector('#inspector-chat-cli .ai-panel-body');
        if (sc) sc.scrollTop = sc.scrollHeight;
    }

    function _dismissEmptyHint() {
        var hint = document.getElementById('cli-empty-hint');
        if (hint) hint.remove();
    }

    function _resetStreamPre() {
        _streamContentEl = null;
        _streamRawText = '';
        _streamMsg = null;
        _lineBuffer = '';
        _toolCards = {};
        _toolCtx = {};
        _workflowDetails = null;
        _workflowCount = 0;
        _workflowLatestText = '';
        _reasoningDetails = null;
        _reasoningCount = 0;
        _finalDetails = null;
        _toolsDetails = null;
        _toolCount = 0;
        _hideTimeoutNotice();
    }

    function _ensureStreamContainer() {
        if (_streamMsg && _streamMsg.isConnected) return _streamMsg;

        var messagesEl = document.getElementById('cli-panel-messages');
        if (!messagesEl) return null;

        _streamMsg = document.createElement('div');
        _streamMsg.className = 'ai-chat-line ai-msg ai-assistant cli-agent-stream';
        var speaker = document.createElement('span');
        speaker.className = 'ai-msg-speaker';
        speaker.textContent = _cliSpeakerLabel('assistant') + '：';
        _streamMsg.appendChild(speaker);
        messagesEl.appendChild(_streamMsg);
        _scrollCliMessages();
        return _streamMsg;
    }

    function _ensureStreamContent() {
        var container = _ensureAnswerFirstShell();
        if (!container) return null;
        var finalBody = _finalDetails!.querySelector('.cli-answer-first-body');
        if (_streamContentEl && _streamContentEl.isConnected && _streamContentEl.parentElement === finalBody) {
            return _streamContentEl;
        }

        _streamContentEl = document.createElement('div');
        _streamContentEl.className = 'cli-agent-output cli-agent-output-inline';
        finalBody!.appendChild(_streamContentEl);
        return _streamContentEl;
    }

    function _processOutputLine(line: string) {
        line = _stripAnsi(line || '');
        var trimmed = line.trim();
        if (!trimmed) return;

        var toolPayload = _tryParseToolLine(trimmed);
        if (toolPayload) {
            _upsertToolCard(toolPayload);
            return;
        }
        if (_isOpenCodeWorkflowLine(trimmed)) {
            _appendWorkflowStep(trimmed);
            return;
        }
        if (/^\[(?:thinking|reasoning)\]/i.test(trimmed) || /^(?:thinking|reasoning):/i.test(trimmed)) {
            _appendReasoningStep(trimmed);
            return;
        }
        var filtered = _filterCliOutput(line ? line + '\n' : '');
        if (!filtered) return;
        var contentEl = _ensureStreamContent();
        if (!contentEl) return;
        _streamRawText += _stripAnsi(filtered);
        _scheduleCliRender(contentEl);
    }

    /* CLI 输出逐行全量重渲染是 O(n²)：200ms 节流 + 结束 flush */
    var _cliRenderTimer: number | null = null;
    var _cliRenderPending = false;

    function _scheduleCliRender(contentEl: HTMLElement | null) {
        if (_cliRenderPending) return;
        _cliRenderPending = true;
        _cliRenderTimer = setTimeout(function() {
            _cliRenderPending = false;
            _cliRenderTimer = null;
            _setCliMarkdown(contentEl, _streamRawText);
        }, 200);
    }

    function _flushCliRender(contentEl: HTMLElement | null) {
        if (_cliRenderTimer) {
            clearTimeout(_cliRenderTimer);
            _cliRenderTimer = null;
        }
        _cliRenderPending = false;
        if (contentEl) {
            _setCliMarkdown(contentEl, _streamRawText);
        }
    }

    function _appendAssistantOutput(content: string) {
        if (!content) return;
        _lineBuffer += content;
        var parts = _lineBuffer.split('\n');
        _lineBuffer = parts.pop() || '';
        for (var i = 0; i < parts.length; i++) {
            _processOutputLine(parts[i]);
        }
    }

    function _flushOutputBuffer() {
        if (!_lineBuffer) return;
        var rest = _lineBuffer;
        _lineBuffer = '';
        _processOutputLine(rest);
    }

    function _setRunningState(running: boolean) {
        _isRunning = running;
        var btn = document.getElementById('cli-send-btn');
        var badge = document.getElementById('cli-mode-badge');
        var input = document.getElementById('cli-input');

        if (btn) {
            if (!_sendBtnDefaultHtml) {
                _sendBtnDefaultHtml = btn.innerHTML;
            }
            (btn as HTMLButtonElement).disabled = false;
            btn.classList.toggle('cli-stop-btn', !!running);
            btn.innerHTML = running ? _STOP_ICON : (_sendBtnDefaultHtml || _SEND_ICON);
            btn.title = running
                ? ((window.t && window.t('cliAgent.stop')) || '停止')
                : ((window.t && window.t('assistant.send')) || '发送');
            btn.setAttribute('aria-label', btn.title);
        }
        if (input) {
            (input as HTMLInputElement).disabled = !!running;
        }

        if (!badge || !_selectedAgent) return;

        if (running) {
            if (!badge.dataset.prevText) {
                badge.dataset.prevText = badge.textContent || '';
            }
            badge.textContent = window.t ? window.t('cliAgent.running') : '运行中…';
            badge.classList.add('cli-agent-running');
        } else {
            if (badge.dataset.prevText) {
                badge.textContent = badge.dataset.prevText;
                delete badge.dataset.prevText;
            }
            badge.classList.remove('cli-agent-running');
        }
    }

    function stopCliAgent() {
        if (!_isRunning || !window.api || !window.api.stopCliAgent) {
            return Promise.resolve({ success: false });
        }
        return window.api.stopCliAgent().then(function(result) {
            if (result && !result.success && window.ToastModule && window.ToastModule.show) {
                window.ToastModule.show(result.message || '无法停止', 'warning');
            }
            return result;
        }).catch(function(err: unknown) {
            if (window.ToastModule && window.ToastModule.show) {
                window.ToastModule.show(err instanceof Error ? err.message : '停止失败', 'error');
            }
            return { success: false };
        });
    }

    const _escapeHtml = window.escapeHtml;

    function _loadSavedCliAgentId() {
        if (window.state && window.state.get) {
            var cached = window.state.get().uiConfig;
            if (cached && cached.cli_agent_id) {
                return Promise.resolve(String(cached.cli_agent_id));
            }
        }
        if (!window.api || !window.api.getUiConfig) {
            return Promise.resolve('');
        }
        return window.api.getUiConfig().then(function(cfg) {
            return (cfg && cfg.cli_agent_id) ? String(cfg.cli_agent_id) : '';
        }).catch(function(err) {
            console.warn('[CliAgent] load cli_agent_id failed:', err);
            return '';
        });
    }

    /** list_cli_agents 返回 */
    interface CliAgentListResult {
        success?: boolean;
        message?: string;
        agents?: CliAgentInfo[];
    }

    function _persistCliAgentSelection(agentId: string) {
        var nextId = agentId || '';
        _savedCliAgentId = nextId;
        if (nextId) {
            _dismissEmptyHint();
        }
        if (window.SettingsModule && window.SettingsModule.persistCliAgentId) {
            return window.SettingsModule.persistCliAgentId(nextId);
        }
        if (!window.api || !window.api.saveUiConfig) return Promise.resolve(null);
        var saver = (window.state && window.state.saveUiConfig)
            ? window.state.saveUiConfig.bind(window.state)
            : window.api.saveUiConfig.bind(window.api);
        return saver({ cli_agent_id: nextId }).catch(function(err) {
            console.warn('[CliAgent] save cli_agent_id failed:', err);
            return null;
        });
    }

    function applySavedAgentId(agentId: string) {
        var nextId = agentId || '';
        _savedCliAgentId = nextId;
        if (nextId) {
            _applyCliAgentSelection(_resolveSavedCliAgentId() || nextId);
            _dismissEmptyHint();
            return;
        }
        _applyCliAgentSelection(null);
    }

    function _resolveSavedCliAgentId() {
        if (!_savedCliAgentId) return null;
        var match = _availableAgents.find(function(a) {
            return a.id === _savedCliAgentId && a.installed;
        });
        return match ? match.id : null;
    }

    function _applyCliAgentSelection(agentId: string | null) {
        _selectedAgent = agentId || null;
        _sessionActive = false;
        var selector = document.getElementById('cli-agent-selector');
        if (selector) {
            (selector as HTMLSelectElement).value = _selectedAgent || '';
        }
        _updateModeBadge();
        _updateSessionBadge();
        _updateInputPlaceholder();
        if (_selectedAgent || _savedCliAgentId) {
            _dismissEmptyHint();
        }
    }

    /**
     * 加载可用的 CLI agent 列表
     */
    function loadAgents() {
        if (!window.api || !window.api.listCliAgents) return Promise.resolve([]);

        return window.api.listCliAgents().then(function(result: CliAgentListResult) {
            if (result && result.success && Array.isArray(result.agents)) {
                _availableAgents = result.agents;
                return _availableAgents;
            }
            var msg = (result && result.message) || 'list_cli_agents 返回异常';
            console.error('[CliAgent]', msg, result);
            return [];
        }).catch(function(err: unknown) {
            console.error('[CliAgent] listCliAgents failed:', err);
            if (window.ToastModule && window.ToastModule.show) {
                window.ToastModule.show(
                    (window.t ? window.t('cli.noAgent') : '未检测到 CLI Agent') + ': ' + (err instanceof Error ? err.message : String(err)),
                    'error'
                );
            }
            return [];
        });
    }

    /**
     * 渲染 agent 选择器到 CLI Tab header
     */
    function renderAgentSelector() {
        var header = document.querySelector('#inspector-chat-cli .ai-panel-header');
        if (!header) return;

        var existing = document.getElementById('cli-agent-selector');
        if (existing) existing.remove();

        var installedAgents = _availableAgents.filter(function(a) { return a.installed; });

        var selector = document.createElement('select');
        selector.id = 'cli-agent-selector';
        selector.className = 'cli-agent-selector';
        selector.title = window.t ? window.t('cliAgent.selectAgent') : '选择 AI Agent';

        // 未安装任何 agent 时仍然保留选择器占位，但提示未安装
        var defaultOption = document.createElement('option');
        defaultOption.value = '';
        defaultOption.textContent = window.t ? window.t('cliAgent.selectAgent') : '选择 Agent';
        selector.appendChild(defaultOption);

        installedAgents.forEach(function(agent) {
            var opt = document.createElement('option');
            opt.value = agent.id;
            opt.textContent = agent.name;
            if (agent.resolved_path) {
                opt.title = '已安装：' + agent.resolved_path;
            }
            selector.appendChild(opt);
        });

        if (installedAgents.length === 0) {
            selector.disabled = true;
            selector.title = window.t ? window.t('cli.noAgent') : '未检测到已安装的 CLI Agent';
        }

        selector.addEventListener('change', function() {
            _applyCliAgentSelection(this.value || null);
            _persistCliAgentSelection(_selectedAgent || '');
        });

        header.appendChild(selector);

        // 模型输入（可选）：透传给支持 -m 的 agent（opencode/codex 等），留空用默认
        var existingModelInput = document.getElementById('cli-model-input');
        if (existingModelInput) existingModelInput.remove();
        var modelInput = document.createElement('input');
        modelInput.id = 'cli-model-input';
        modelInput.type = 'text';
        modelInput.className = 'cli-model-input';
        modelInput.placeholder = window.t ? window.t('cliAgent.modelPlaceholder') : '模型(可空)';
        modelInput.title = window.t ? window.t('cliAgent.modelTitle') : '指定模型，留空用默认';
        header.appendChild(modelInput);

        var existingSessionBadge = document.getElementById('cli-session-badge');
        if (existingSessionBadge) existingSessionBadge.remove();
        var sessionBadge = document.createElement('span');
        sessionBadge.id = 'cli-session-badge';
        sessionBadge.className = 'cli-session-badge';
        sessionBadge.hidden = true;
        header.appendChild(sessionBadge);

        var existingNewBtn = document.getElementById('cli-agent-new-session');
        if (existingNewBtn) existingNewBtn.remove();
        var newSessionBtn = document.createElement('button');
        newSessionBtn.id = 'cli-agent-new-session';
        newSessionBtn.type = 'button';
        newSessionBtn.className = 'cli-agent-generate-btn cli-agent-new-session-btn';
        newSessionBtn.title = window.t ? window.t('cliAgent.newSession') : '新对话';
        newSessionBtn.textContent = window.t ? window.t('cliAgent.newSession') : '新对话';
        newSessionBtn.addEventListener('click', function(e) {
            e.preventDefault();
            startNewCliSession();
        });
        header.appendChild(newSessionBtn);

        var restored = _resolveSavedCliAgentId();
        if (restored) {
            _applyCliAgentSelection(restored);
        }

        // 生成 AGENTS.md 按钮
        var existingBtn = document.getElementById('cli-agent-generate-md');
        if (existingBtn) existingBtn.remove();

        var generateBtn = document.createElement('button');
        generateBtn.id = 'cli-agent-generate-md';
        generateBtn.className = 'cli-agent-generate-btn';
        generateBtn.title = window.t ? window.t('cliAgent.generateMd') : '生成 AGENTS.md';
        generateBtn.innerHTML = '<svg viewBox="0 0 24 24" width="12" height="12" fill="none" stroke="currentColor" stroke-width="2" stroke-linecap="round" stroke-linejoin="round"><path d="M14 2H6a2 2 0 0 0-2 2v16a2 2 0 0 0 2 2h12a2 2 0 0 0 2-2V8z"></path><polyline points="14 2 14 8 20 8"></polyline></svg>';
        generateBtn.addEventListener('click', function(e) {
            e.preventDefault();
            _generateAgentsMd();
        });

        header.appendChild(generateBtn);
    }

    function _updateModeBadge() {
        var badge = document.getElementById('cli-mode-badge');
        if (!badge) return;

        if (_selectedAgent) {
            var agent = _availableAgents.find(function(a) { return a.id === _selectedAgent; });
            badge.textContent = agent ? agent.name : _selectedAgent;
            badge.classList.add('cli-agent-active');
            badge.hidden = false;
        } else {
            badge.textContent = window.t ? window.t('cliAgent.selectAgent') : '选择 Agent';
            badge.classList.remove('cli-agent-active');
            badge.hidden = true;
        }
    }

    function _updateInputPlaceholder() {
        var input = document.getElementById('cli-input');
        if (!input) return;
        var inputEl = input as HTMLInputElement;
        if (_selectedAgent) {
            var agent = _availableAgents.find(function(a) { return a.id === _selectedAgent; });
            var name = agent ? agent.name : _selectedAgent;
            inputEl.placeholder = window.t ? window.t('assistant.cli.placeholder', { agent: name }) : ('发送给 ' + name + '...');
        } else {
            inputEl.placeholder = window.t ? window.t('cli.inputPlaceholder') : '输入指令...';
        }
    }

    /**
     * 生成 Vault AGENTS.md
     */
    function _generateAgentsMd() {
        if (!window.api || !window.api.generateVaultAgentsMd) {
            if (window.ToastModule && window.ToastModule.show) {
                window.ToastModule.show('API 不可用', 'error');
            }
            return;
        }

        if (window.ToastModule && window.ToastModule.show) {
            window.ToastModule.show(window.t ? window.t('cliAgent.generating') : '正在生成 AGENTS.md...', 'info');
        }

        window.api.generateVaultAgentsMd().then(function(result) {
            if (result && result.success) {
                var msg = (window.t ? window.t('cliAgent.generateSuccess') : 'AGENTS.md 已生成') +
                    (result.note_count !== undefined ?
                    '（' + result.note_count + ' 篇笔记，' + result.topic_count + ' 个主题）' : '');
                if (window.ToastModule && window.ToastModule.show) {
                    window.ToastModule.show(msg, 'success');
                }
            } else {
                if (window.ToastModule && window.ToastModule.show) {
                    window.ToastModule.show(result && result.message || (window.t ? window.t('cliAgent.generateFailed') : '生成失败'), 'error');
                }
            }
        }).catch(function(err: unknown) {
            if (window.ToastModule && window.ToastModule.show) {
                window.ToastModule.show((window.t ? window.t('cliAgent.generateFailed') : '生成失败') + ': ' + (err instanceof Error ? err.message : ''), 'error');
            }
        });
    }

    function _getAgentName(agentId: string) {
        var agent = _availableAgents.find(function(a) { return a.id === agentId; });
        return agent ? agent.name : agentId;
    }

    function _cliSpeakerLabel(role: string) {
        if (role === 'user') {
            return (window.t && window.t('assistant.userLabel')) || '你';
        }
        if (role === 'error' || role === 'system') {
            return (window.t && window.t('assistant.system')) || '系统';
        }
        return _getAgentName(_selectedAgent || '') || 'CLI';
    }

    function _appendCliMessage(role: string, content: string) {
        var messagesEl = document.getElementById('cli-panel-messages');
        if (!messagesEl) return;

        var msg = document.createElement('div');
        msg.className = 'ai-chat-line ai-msg ai-' + role;
        var speaker = document.createElement('span');
        speaker.className = 'ai-msg-speaker';
        speaker.textContent = _cliSpeakerLabel(role) + '：';

        if (role === 'user' || role === 'error' || role === 'system') {
            var body = document.createElement('span');
            body.className = 'ai-msg-content';
            body.textContent = content;
            msg.appendChild(speaker);
            msg.appendChild(body);
        } else {
            var bodyDiv = document.createElement('div');
            bodyDiv.className = 'cli-agent-output cli-agent-output-inline';
            _setCliMarkdown(bodyDiv, content);
            msg.appendChild(speaker);
            msg.appendChild(bodyDiv);
        }
        messagesEl.appendChild(msg);
        _scrollCliMessages();
    }

    /**
     * 发送消息（CLI Tab 专用）
     */
    function sendCliMessage(prompt: string, options?: { newSession?: boolean }) {
        if (_isRunning) {
            if (window.ToastModule && window.ToastModule.show) {
                window.ToastModule.show(window.t ? window.t('cliAgent.starting') : '上一个任务还在运行', 'warning');
            }
            return Promise.resolve({ success: false, message: '上一个任务还在运行' });
        }

        if (!_selectedAgent) {
            if (window.ToastModule && window.ToastModule.show) {
                window.ToastModule.show(window.t ? window.t('cliAgent.selectAgent') : '请先选择 CLI Agent', 'warning');
            }
            return Promise.resolve({ success: false, message: '未选择 CLI Agent' });
        }

        var opts = options || {};

        _dismissEmptyHint();
        _setRunningState(true);
        _resetStreamPre();
        _appendCliMessage('user', prompt);

        var modelInput = document.getElementById('cli-model-input') as HTMLInputElement | null;
        var model = (modelInput && modelInput.value.trim()) || '';

        return window.api.runCliAgent(_selectedAgent, prompt, '', {
            newSession: !!opts.newSession,
            model: model || undefined
        }).then(function(result) {
            if (result && result.success && result.started) {
                return { success: true };
            }
            _setRunningState(false);
            _appendCliMessage('error', (result && result.message) || (window.t ? window.t('cliAgent.failed') : '启动失败'));
            return { success: false, message: result && result.message };
        }).catch(function(err: unknown) {
            _setRunningState(false);
            var message = err instanceof Error ? err.message : '执行异常';
            _appendCliMessage('error', message);
            return { success: false, message: message };
        });
    }

    /**
     * 处理 CLI agent 事件
     */
    function handleEvent(payload: CliAgentEvent) {
        if (!payload || typeof payload !== 'object') return;

        var type = payload.type;

        if (type === 'cli_agent_start') {
            _setRunningState(true);
            _showRunningWorkflow();
            if (payload.sandbox_enforced === false) {
                var sbNote = window.t ? window.t('cliAgent.sandboxDegradedNotice') : '本次未启用系统级写沙箱（跨目录约束主要依赖提示词，请谨慎处理外部文件写入）。';
                _appendCliMessage('system', sbNote);
            }
            if (payload.continue_session) {
                _sessionActive = true;
                _updateSessionBadge();
            }
        } else if (type === 'cli_agent_tool') {
            _upsertToolCard(payload);
        } else if (type === 'cli_agent_output') {
            _appendAssistantOutput(payload.content || '');
        } else if (type === 'cli_agent_timeout_warning') {
            _showTimeoutNotice(payload);
        } else if (type === 'cli_agent_done') {
            _flushOutputBuffer();
            _flushCliRender(_streamContentEl);
            _finalizeWorkflow();
            _finalizeReasoning();
            _hideTimeoutNotice();
            _sessionActive = true;
            _updateSessionBadge();
            _setRunningState(false);
            _resetStreamPre();
        } else if (type === 'cli_agent_error') {
            _flushOutputBuffer();
            _flushCliRender(_streamContentEl);
            _finalizeWorkflow();
            _finalizeReasoning();
            _hideTimeoutNotice();
            _setRunningState(false);
            _resetStreamPre();
            if (payload.stopped_by_user) {
                _appendCliMessage('system', window.t ? window.t('cliAgent.stopped') : '任务已停止');
            } else {
                _sessionActive = false;
                _updateSessionBadge();
                _appendCliMessage('error', payload.message || (window.t ? window.t('cliAgent.failed') : 'CLI agent 执行失败'));
            }
        }
    }

    function _ensureBindings() {
        if (_bindingsDone) return;

        const input = document.getElementById('cli-input') as HTMLInputElement | null;
        const sendBtn = document.getElementById('cli-send-btn');
        if (!input || !sendBtn) return;

        input.addEventListener('keydown', function(e: KeyboardEvent) {
            if (e.key !== 'Enter') return;
            if (e.shiftKey) return;
            e.preventDefault();
            var prompt = input.value.trim();
            if (!prompt) return;
            input.value = '';
            sendCliMessage(prompt);
        });

        sendBtn.addEventListener('click', function() {
            if (_isRunning) {
                stopCliAgent();
                return;
            }
            var prompt = input.value.trim();
            if (!prompt) return;
            input.value = '';
            sendCliMessage(prompt);
        });

        _bindingsDone = true;
    }

    function init() {
        _ensureBindings();
        _updateModeBadge();
        // 延迟合并的单次加载：agents 列表 + 保存的 agent id（uiConfig 已由
        // state 门面预热，_loadSavedCliAgentId 走缓存路径不再发 RPC）
        setTimeout(function() {
            Promise.all([loadAgents(), _loadSavedCliAgentId()]).then(function(results) {
                _savedCliAgentId = results[1] || '';
                if (_savedCliAgentId) {
                    _dismissEmptyHint();
                }
                renderAgentSelector();
            });
        }, 1000);
    }

    window.CliAgentModule = {
        init: init,
        loadAgents: loadAgents,
        renderAgentSelector: renderAgentSelector,
        sendMessage: sendCliMessage,
        stopMessage: stopCliAgent,
        startNewSession: startNewCliSession,
        handleEvent: handleEvent,
        applySavedAgentId: applySavedAgentId,
        getSelectedAgent: function() { return _selectedAgent; },
        isRunning: function() { return _isRunning; },
        isCliAgentMode: function() { return _selectedAgent !== null; }
    };

    // init() 由 main.mjs 在 import 本模块时显式调用，不再监听 DOMContentLoaded
})();
