// ============================================================================
// settings.js —— 设置面板薄主入口
// 职责：tab 切换协调、设置面板/导航的全局事件绑定、子模块初始化编排、
//       组装对外 window.SettingsModule（公开方法签名与拆分前完全一致）。
// 子模块（须先于本文件加载，见 main.mjs 顺序契约）：
//   settings-general.js    -> window.SettingsGeneral（API 配置/排版/语言/可靠性）
//   settings-components.js -> window.SettingsComponents（RAG/组件/CLI/合并阈值）
//   settings-semantic.js   -> window.SettingsSemantic（语义工作台设置）
// ============================================================================
(function() { 'use strict';

// 设置导航：左侧 8 个页面，一页只显示一块设置（不再把多个面板堆在同一导航项下）
// 分组标题只负责侧栏视觉归类：基础 / 知识库 / 系统
var SETTINGS_PAGES = ['model', 'appearance', 'organize', 'qa', 'semantic', 'rag-maintenance', 'cli', 'maintenance'];
var SETTINGS_LEGACY_ALIASES: Record<string, string> = {
    general: 'model',
    knowledge: 'organize',
    advanced: 'cli',
    about: 'model',
};

function switchSettingsTab(tab: string) {
    var target = SETTINGS_LEGACY_ALIASES[tab] || tab;
    if (SETTINGS_PAGES.indexOf(target) === -1) target = 'model';
    document.querySelectorAll('.settings-nav-btn[data-tab]').forEach((btn: any) => {
        btn.classList.toggle('active', btn.dataset.tab === target);
    });
    document.querySelectorAll('.settings-tab').forEach(tabEl => {
        tabEl.classList.toggle('active', tabEl.id === 'tab-' + target);
    });
    var aboutDialog = document.getElementById('settings-about-dialog');
    if (aboutDialog) aboutDialog.classList.remove('active');
    if (target === 'rag-maintenance') {
        window.SettingsComponents!.refreshStorageUsage();
    }
    if (target === 'cli') {
        window.SettingsComponents!.initCliSettings();
        window.SettingsComponents!.refreshCliAgentsSettings();
    }
    if (target === 'organize' && window.OrganizeRulesModule && window.OrganizeRulesModule.load) {
        window.OrganizeRulesModule.load();
    }
    if (target === 'maintenance') {
        window.SettingsGeneral!.initReliabilitySettings!();
    }
}

// 本模块由 main.mjs 动态 import，执行时 DOM 已解析完成，直接初始化（不再依赖 DOMContentLoaded 重放）
(function() {
    var settingsPanel = document.getElementById('settings-panel');
    if (settingsPanel) {
        settingsPanel.addEventListener('click', function(e) {
            if (e.target === settingsPanel) window.SettingsGeneral!.closeSettingsPanel!();
        });
    }

    var settingsNav = document.getElementById('settings-nav');
    if (settingsNav) {
        settingsNav.addEventListener('click', function(e) {
            var btn = (e.target as Element).closest('.settings-nav-btn') as HTMLElement | null;
            if (btn && btn.dataset.tab) {
                switchSettingsTab(btn.dataset.tab);
            }
        });
    }

    var aboutBtn = document.getElementById('settings-about-btn');
    var aboutDialog = document.getElementById('settings-about-dialog');
    if (aboutBtn && aboutDialog) {
        var dialogEl = aboutDialog;
        aboutBtn.addEventListener('click', function() {
            dialogEl.classList.add('active');
        });
        var aboutClose = document.getElementById('settings-about-close');
        if (aboutClose) {
            aboutClose.addEventListener('click', function() {
                dialogEl.classList.remove('active');
            });
        }
        dialogEl.addEventListener('click', function(e) {
            if (e.target === dialogEl) dialogEl.classList.remove('active');
        });
    }

    window.SettingsComponents!.initRagSettings();
    window.SettingsComponents!.initCliSettings();
    window.SettingsComponents!.initIngestAutoSettings();
    window.SettingsComponents!.initAutoTopicSettings();
    window.SettingsComponents!.initTopicAutoThresholdSettings();
    window.SettingsComponents!.initMergePresetSettings();
    window.SettingsComponents!.initMergeAdvancedSettings();
    window.SettingsSemantic!.initSemanticWorkbenchSettings!();
})();

// ---------------------------------------------------------------------------
// 对外接口：window.SettingsModule（签名与拆分前保持一致）
// ---------------------------------------------------------------------------

window.SettingsModule = {
    saveApiConfig: window.SettingsGeneral!.saveApiConfig,
    loadApiConfigToForm: window.SettingsGeneral!.loadApiConfigToForm,
    refreshLog: window.SettingsGeneral!.refreshLog,
    closeSettingsPanel: window.SettingsGeneral!.closeSettingsPanel,
    switchSettingsTab,
    resetApiConfig: window.SettingsGeneral!.resetApiConfig,
    saveFontSize: window.SettingsGeneral!.saveFontSize,
    saveFontFamily: window.SettingsGeneral!.saveFontFamily,
    saveTypographySettings: window.SettingsGeneral!.saveTypographySettings,
    applyTypographyToForm: window.SettingsGeneral!.applyTypographyToForm,
    loadUiConfigToForm: window.SettingsGeneral!.loadUiConfigToForm,
    setLocale: window.SettingsGeneral!.setLocale,
    initRagSettings: window.SettingsComponents!.initRagSettings,
    initIngestAutoSettings: window.SettingsComponents!.initIngestAutoSettings,
    initTopicAutoThresholdSettings: window.SettingsComponents!.initTopicAutoThresholdSettings,
    initMergePresetSettings: window.SettingsComponents!.initMergePresetSettings,
    initMergeAdvancedSettings: window.SettingsComponents!.initMergeAdvancedSettings,
    applyMergeAdvancedToForm: window.SettingsComponents!.applyMergeAdvancedToForm,
    initCliSettings: window.SettingsComponents!.initCliSettings,
    applyRagSettingsToForm: window.SettingsComponents!.applyRagSettingsToForm,
    applyCliSettingsToForm: window.SettingsComponents!.applyCliSettingsToForm,
    refreshCliAgentsSettings: window.SettingsComponents!.refreshCliAgentsSettings,
    persistCliAgentId: window.SettingsComponents!.persistCliAgentId,
    syncCliAgentSelectors: window.SettingsComponents!.syncCliAgentSelectors,
    applySemanticSettingsToForm: window.SettingsSemantic!.applySemanticSettingsToForm,
    initSemanticWorkbenchSettings: window.SettingsSemantic!.initSemanticWorkbenchSettings,
    saveSemanticWorkbenchConfig: window.SettingsSemantic!.saveSemanticWorkbenchConfig,
    // backward-compatible aliases
    initAssistantSettings: window.SettingsComponents!.initAssistantSettings,
    applyAssistantSettingsToForm: window.SettingsComponents!.applyAssistantSettingsToForm,
};

window.saveApiConfig = window.SettingsGeneral!.saveApiConfig!;
window.refreshLog = window.SettingsGeneral!.refreshLog!;
window.closeSettingsPanel = window.SettingsGeneral!.closeSettingsPanel!;
window.resetApiConfig = window.SettingsGeneral!.resetApiConfig!;

})();
