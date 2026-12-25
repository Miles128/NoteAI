/**
 * view-mode.ts —— 顶部栏「工作台 / 笔记 / 图谱 / 问答」四态分段图标切换。
 *
 * 四态互斥：
 * - home：工作台（隐藏正文与图谱，显示首页工作台）；
 * - notes：笔记主界面（关闭图形与对话面板）；
 * - graph：图形面板（关闭对话面板）；
 * - chat：整页对话（右侧区域全部让给对话面板，隐藏笔记列与正文）。
 */
(function() { 'use strict';

type ViewMode = 'home' | 'notes' | 'graph' | 'chat';

function isGraphOpen(): boolean {
    var panel = document.getElementById('graph-panel');
    return !!panel && panel.style.display !== 'none';
}

function isChatOpen(): boolean {
    var panel = document.getElementById('ai-panel');
    return !!panel && panel.classList.contains('ai-panel-visible');
}

function isHomeOpen(): boolean {
    var home = document.getElementById('home-dashboard');
    var contentPanel = document.getElementById('content-panel');
    if (!home || home.style.display === 'none') return false;
    if (contentPanel && contentPanel.style.display === 'none') return false;
    return true;
}

function currentMode(): ViewMode {
    if (isGraphOpen()) return 'graph';
    if (isChatOpen()) return 'chat';
    if (isHomeOpen()) return 'home';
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

function closeChatIfOpen(): void {
    if (!isChatOpen()) return;
    if (window.AssistantModule && typeof window.AssistantModule.closePage === 'function') {
        window.AssistantModule.closePage();
    }
    if (isChatOpen() && window.AssistantModule && window.AssistantModule.close) {
        window.AssistantModule.close();
    }
}

function showHome(): void {
    closeChatIfOpen();
    closeGraphIfOpen();
    if (window.HomeDashboardModule && typeof window.HomeDashboardModule.show === 'function') {
        window.HomeDashboardModule.show();
    } else {
        var contentPanel = document.getElementById('content-panel');
        var home = document.getElementById('home-dashboard');
        var content = document.getElementById('content-area');
        var preview = document.getElementById('preview-panel');
        if (contentPanel) contentPanel.style.display = 'flex';
        if (home) home.style.display = '';
        if (content) content.style.display = 'none';
        if (preview) preview.style.display = 'none';
    }
}

function switchMode(mode: string): void {
    var target: ViewMode = (mode === 'graph' || mode === 'chat' || mode === 'home') ? mode : 'notes';

    if (target === 'chat' && window.AIGate && !window.AIGate.guard('chat')) return;

    if (target === 'home') {
        showHome();
        sync();
        return;
    }

    if (target === 'notes') {
        closeChatIfOpen();
        closeGraphIfOpen();
        var preview = document.getElementById('preview-panel');
        var home = document.getElementById('home-dashboard');
        var content = document.getElementById('content-area');
        var contentPanel = document.getElementById('content-panel');
        if (home) home.style.display = 'none';
        if (window.AppState && window.AppState.selectedFilePath) {
            if (preview) preview.style.display = 'flex';
            if (contentPanel) contentPanel.style.display = 'none';
            if (content) content.style.display = 'none';
        } else {
            if (preview) preview.style.display = 'none';
            if (contentPanel) contentPanel.style.display = 'flex';
            if (content) content.style.display = '';
        }
        sync();
        return;
    }

    if (target === 'graph') {
        closeChatIfOpen();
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
    var home = document.getElementById('home-dashboard');
    var contentArea = document.getElementById('content-area');
    if (graphPanel) observer.observe(graphPanel, { attributes: true, attributeFilter: ['style'] });
    if (aiPanel) observer.observe(aiPanel, { attributes: true, attributeFilter: ['class'] });
    if (home) observer.observe(home, { attributes: true, attributeFilter: ['style'] });
    if (contentArea) observer.observe(contentArea, { attributes: true, attributeFilter: ['style'] });
}

function bindNavButtons(): void {
    document.querySelectorAll('#view-mode-switch [data-view-mode]').forEach(function(el) {
        var btn = el as HTMLElement;
        if (btn.dataset.viewModeBound === '1') return;
        btn.dataset.viewModeBound = '1';
        btn.addEventListener('click', function(e) {
            e.preventDefault();
            e.stopPropagation();
            switchMode(btn.getAttribute('data-view-mode') || 'notes');
        });
    });
}

var api = {
    currentMode: currentMode,
    sync: sync,
    switchMode: switchMode,
    closeGraphIfOpen: closeGraphIfOpen,
    showHome: showHome,
};

window.ViewMode = api;
window.switchViewMode = switchMode;

bindNavButtons();
observePanelState();
sync();

})();
