/**
 * view-mode.ts —— 顶部栏「笔记 / 图形 / 对话」三态切换。
 *
 * 三态互斥：
 * - notes：仅笔记主界面（关闭图形与对话面板）；
 * - graph：图形面板（关闭对话面板）；
 * - chat：整页对话（右侧区域全部让给对话面板，隐藏笔记列与正文）。
 */
(function() { 'use strict';

type ViewMode = 'notes' | 'graph' | 'chat';

function isGraphOpen(): boolean {
    var panel = document.getElementById('graph-panel');
    return !!panel && panel.style.display !== 'none';
}

function isChatOpen(): boolean {
    var panel = document.getElementById('ai-panel');
    return !!panel && panel.classList.contains('ai-panel-visible');
}

function currentMode(): ViewMode {
    if (isGraphOpen()) return 'graph';
    if (isChatOpen()) return 'chat';
    return 'notes';
}

function sync(): ViewMode {
    var mode = currentMode();
    document.querySelectorAll('#view-mode-switch [data-view-mode]').forEach(function(el) {
        var btn = el as HTMLElement;
        var active = btn.getAttribute('data-view-mode') === mode;
        btn.classList.toggle('is-active', active);
        btn.setAttribute('aria-pressed', active ? 'true' : 'false');
    });
    return mode;
}

function closeGraphIfOpen(): void {
    if (isGraphOpen() && typeof window.toggleGraphPanel === 'function') {
        window.toggleGraphPanel();
    }
}

function switchMode(mode: string): void {
    var target: ViewMode = mode === 'graph' || mode === 'chat' ? mode : 'notes';

    if (target === 'chat' && window.AIGate && !window.AIGate.guard('chat')) return;

    if (target === 'notes') {
        if (isChatOpen() && window.AssistantModule && window.AssistantModule.close) {
            window.AssistantModule.close();
        }
        closeGraphIfOpen();
        sync();
        return;
    }

    if (target === 'graph') {
        if (isChatOpen() && window.AssistantModule && window.AssistantModule.close) {
            window.AssistantModule.close();
        }
        if (!isGraphOpen() && typeof window.toggleGraphPanel === 'function') {
            window.toggleGraphPanel();
        }
        sync();
        return;
    }

    // chat：关闭图形后进入整页对话（右侧区域只显示对话）。
    closeGraphIfOpen();
    if (window.AssistantModule && window.AssistantModule.ensurePageOpen) {
        window.AssistantModule.ensurePageOpen();
    } else if (window.AssistantModule && window.AssistantModule.ensureOpen) {
        window.AssistantModule.ensureOpen();
    }
    sync();
}

function observePanelState(): void {
    if (typeof MutationObserver === 'undefined') return;
    var observer = new MutationObserver(function() { sync(); });
    var graphPanel = document.getElementById('graph-panel');
    var aiPanel = document.getElementById('ai-panel');
    if (graphPanel) observer.observe(graphPanel, { attributes: true, attributeFilter: ['style'] });
    if (aiPanel) observer.observe(aiPanel, { attributes: true, attributeFilter: ['class'] });
}

var api = {
    currentMode: currentMode,
    sync: sync,
    switchMode: switchMode,
    closeGraphIfOpen: closeGraphIfOpen,
};

window.ViewMode = api;
window.switchViewMode = switchMode;

observePanelState();
sync();

})();
