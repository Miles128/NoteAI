// RAG 助手设置 / 组件管理（从 settings-components.ts 下沉）
import { saveAssistantUiConfig } from './shared';

// ---------------------------------------------------------------------------
// RAG 助手设置 / 组件管理
// ---------------------------------------------------------------------------

const MAX_EXTRA_WORKSPACES = 12;
var _extraWorkspaces: string[] = [];

function _setExtraWorkspacesStatus(text: string, isError?: boolean) {
    var el = document.getElementById('settings-rag-extra-workspaces-status');
    if (!el) return;
    el.textContent = text || '';
    el.style.color = isError ? 'var(--danger, #c0392b)' : '';
}

function _renderExtraWorkspaces(list: any) {
    _extraWorkspaces = (Array.isArray(list) ? list : []).filter(function(item: any) {
        return typeof item === 'string' && item;
    });
    var container = document.getElementById('settings-rag-extra-workspaces-list');
    if (!container) return;
    var listEl: HTMLElement = container;
    container.innerHTML = '';
    if (!_extraWorkspaces.length) {
        var empty = document.createElement('div');
        empty.className = 'settings-hint';
        empty.textContent = window.t('settings.ragExtraWorkspacesEmpty');
        container.appendChild(empty);
        return;
    }
    _extraWorkspaces.forEach(function(path) {
        var row = document.createElement('div');
        row.className = 'settings-extra-workspace-row';
        row.style.cssText = 'display:flex;align-items:center;justify-content:space-between;gap:8px;padding:6px 8px;border:1px solid var(--border);border-radius:6px';
        var pathEl = document.createElement('span');
        pathEl.className = 'settings-extra-workspace-path';
        pathEl.textContent = path;
        pathEl.title = path;
        pathEl.style.cssText = 'font-size:12px;overflow:hidden;text-overflow:ellipsis;white-space:nowrap;flex:1';
        var indexBtn = document.createElement('button');
        indexBtn.type = 'button';
        indexBtn.className = 'btn btn-secondary settings-extra-workspace-index';
        indexBtn.textContent = window.t('settings.ragExtraWorkspacesIndexBtn');
        indexBtn.setAttribute('data-path', path);
        var removeBtn = document.createElement('button');
        removeBtn.type = 'button';
        removeBtn.className = 'btn btn-secondary settings-extra-workspace-remove';
        removeBtn.textContent = window.t('settings.ragExtraWorkspacesRemove');
        removeBtn.setAttribute('data-path', path);
        row.appendChild(pathEl);
        row.appendChild(indexBtn);
        row.appendChild(removeBtn);
        listEl.appendChild(row);
    });
}

async function _saveExtraWorkspaces(next: string[], messageKey: string) {
    var previous = _extraWorkspaces.slice();
    var result = await saveAssistantUiConfig({ rag_extra_workspaces: next });
    if (!result || !result.success) {
        _setExtraWorkspacesStatus(window.t('settings.ragExtraWorkspacesSaveFailed', {
            message: (result && result.message) || window.t('common.unknownError'),
        }), true);
        return;
    }
    var saved = Array.isArray(result.rag_extra_workspaces) ? result.rag_extra_workspaces : next;
    _renderExtraWorkspaces(saved);
    if (messageKey === 'settings.ragExtraWorkspacesAdded' && saved.length <= previous.length) {
        _setExtraWorkspacesStatus(window.t('settings.ragExtraWorkspacesDuplicate'), true);
    } else {
        _setExtraWorkspacesStatus(window.t(messageKey), false);
    }
    try {
        if (window.state && window.state.loadUiConfig) await window.state.loadUiConfig(true);
    } catch (_e) { /* noop */ }
}

function _bindExtraWorkspaceControls() {
    var addBtn = document.getElementById('settings-rag-extra-workspaces-add') as HTMLButtonElement | null;
    if (addBtn && !addBtn.dataset.bound) {
        addBtn.dataset.bound = '1';
        addBtn.addEventListener('click', async function() {
            if (!window.api || !window.api.browseFolder) return;
            var folder = '';
            try {
                folder = await window.api.browseFolder();
            } catch (e) {
                _setExtraWorkspacesStatus(window.t('settings.ragExtraWorkspacesSaveFailed', {
                    message: (e as Error).message || String(e),
                }), true);
                return;
            }
            if (!folder) return;
            if (_extraWorkspaces.indexOf(folder) !== -1) {
                _setExtraWorkspacesStatus(window.t('settings.ragExtraWorkspacesDuplicate'), true);
                return;
            }
            if (_extraWorkspaces.length >= MAX_EXTRA_WORKSPACES) {
                _setExtraWorkspacesStatus(
                    window.t('settings.ragExtraWorkspacesLimit', { max: MAX_EXTRA_WORKSPACES }),
                    true
                );
                return;
            }
            await _saveExtraWorkspaces(_extraWorkspaces.concat([folder]), 'settings.ragExtraWorkspacesAdded');
        });
    }
    var container = document.getElementById('settings-rag-extra-workspaces-list');
    if (container && !container.dataset.bound) {
        container.dataset.bound = '1';
        container.addEventListener('click', async function(ev: any) {
            var target = ev && ev.target;
            var btn = target && target.closest ? target.closest('.settings-extra-workspace-remove') : null;
            if (!btn) {
                var indexBtn = target && target.closest ? target.closest('.settings-extra-workspace-index') : null;
                if (!indexBtn) return;
                var idxPath = indexBtn.getAttribute('data-path') || '';
                if (!idxPath || !window.api || !window.api.ragRebuildIndex) return;
                try {
                    var res = await window.api.ragRebuildIndex({ workspace: idxPath });
                    if (res && res.success) {
                        _setExtraWorkspacesStatus(window.t('settings.ragExtraWorkspacesIndexStarted', { path: idxPath }), false);
                    } else {
                        _setExtraWorkspacesStatus(window.t('settings.ragExtraWorkspacesIndexFailed', {
                            message: (res && res.message) || window.t('common.unknownError'),
                        }), true);
                    }
                } catch (e) {
                    _setExtraWorkspacesStatus(window.t('settings.ragExtraWorkspacesIndexFailed', {
                        message: (e as Error).message || String(e),
                    }), true);
                }
                return;
            }
            var path = btn.getAttribute('data-path') || '';
            if (!path) return;
            var next = _extraWorkspaces.filter(function(item: string) { return item !== path; });
            await _saveExtraWorkspaces(next, 'settings.ragExtraWorkspacesRemoved');
        });
    }
}

export function applyRagSettingsToForm(uiConfig: any) {
    var ragEl = document.getElementById('settings-assistant-rag-enabled') as HTMLInputElement | null;
    if (ragEl) {
        ragEl.checked = uiConfig.rag_enabled === true;
    }
    var webSearchEl = document.getElementById('settings-rag-web-search-enabled') as HTMLInputElement | null;
    if (webSearchEl) {
        webSearchEl.checked = uiConfig.rag_web_search_enabled === true;
    }
    _renderExtraWorkspaces(uiConfig.rag_extra_workspaces);
    _bindExtraWorkspaceControls();
    var criticEl = document.getElementById('settings-answer-critic-enabled') as HTMLInputElement | null;
    if (criticEl) {
        criticEl.checked = uiConfig.answer_eval_critic_enabled === true;
    }
    updateRagIndexCardVisibility(uiConfig.rag_enabled === true);

    var hydeEl = document.getElementById('settings-rag-hyde-enabled') as HTMLInputElement | null;
    if (hydeEl) {
        hydeEl.checked = uiConfig.rag_hyde_enabled !== false;
    }
    var hydeThresholdEl = document.getElementById('settings-rag-hyde-threshold') as HTMLInputElement | null;
    if (hydeThresholdEl) {
        hydeThresholdEl.value = uiConfig.rag_hyde_threshold != null ? uiConfig.rag_hyde_threshold : 0.33;
    }
    var rerankEl = document.getElementById('settings-rag-rerank-enabled') as HTMLInputElement | null;
    if (rerankEl) {
        rerankEl.checked = uiConfig.rag_rerank_enabled !== false;
    }
    var rerankSkipEl = document.getElementById('settings-rag-rerank-skip-score') as HTMLInputElement | null;
    if (rerankSkipEl) {
        rerankSkipEl.value = uiConfig.rag_rerank_skip_score != null ? uiConfig.rag_rerank_skip_score : 0.75;
    }
    var denseEl = document.getElementById('settings-rag-dense-weight') as HTMLInputElement | null;
    if (denseEl) {
        var denseWeight = uiConfig.rag_dense_weight != null ? uiConfig.rag_dense_weight : 0.7;
        denseEl.value = String(Math.round(denseWeight * 100));
    }
    var topKEl = document.getElementById('settings-rag-top-k') as HTMLInputElement | null;
    if (topKEl) {
        var savedTopK = uiConfig.rag_top_k != null ? parseInt(String(uiConfig.rag_top_k), 10) : 5;
        if (isNaN(savedTopK)) savedTopK = 5;
        topKEl.value = String(Math.min(8, Math.max(4, savedTopK)));
    }
    var onnxEl = document.getElementById('settings-rag-onnx-threads') as HTMLSelectElement | null;
    if (onnxEl) {
        var savedThreads = uiConfig.rag_onnx_threads != null ? parseInt(String(uiConfig.rag_onnx_threads), 10) : 0;
        if (isNaN(savedThreads) || savedThreads < 0) savedThreads = 0;
        if (![0, 2, 4, 8].includes(savedThreads)) {
            var rawThreads = savedThreads;
            savedThreads = [2, 4, 8].reduce(function (a: number, b: number) {
                return Math.abs(b - rawThreads) < Math.abs(a - rawThreads) ? b : a;
            });
        }
        onnxEl.value = String(savedThreads);
    }
    _updateDenseWeightHint();

    refreshRagIndexStatus();
    refreshComponentsStatus();
    refreshStorageUsage();
    void loadUserProfileToForm();
}

function _updateProfileCount() {
    var area = document.getElementById('settings-user-profile-md') as HTMLTextAreaElement | null;
    var countEl = document.getElementById('settings-user-profile-count');
    if (area && countEl) countEl.textContent = (area.value || '').length + ' / 4000';
}

function _setProfileStatus(text: string) {
    var statusEl = document.getElementById('settings-user-profile-status');
    if (statusEl) statusEl.textContent = text;
}

async function loadUserProfileToForm() {
    var area = document.getElementById('settings-user-profile-md') as HTMLTextAreaElement | null;
    if (!area || !window.api || typeof window.api.getUserProfile !== 'function') return;
    try {
        var res = await window.api.getUserProfile();
        if (res && res.success) {
            area.value = res.profile_md || '';
            _updateProfileCount();
        }
    } catch (e) {
        _setProfileStatus(window.t('settings.profileLoadFailed', { message: (e as Error).message || String(e) }));
    }
}

function bindUserProfileEditor() {
    var area = document.getElementById('settings-user-profile-md') as HTMLTextAreaElement | null;
    if (area && !area.dataset.bound) {
        area.dataset.bound = '1';
        area.addEventListener('input', _updateProfileCount);
    }
    var saveBtn = document.getElementById('settings-user-profile-save') as HTMLButtonElement | null;
    if (saveBtn && !saveBtn.dataset.bound) {
        const btn: HTMLButtonElement = saveBtn;
        btn.dataset.bound = '1';
        btn.addEventListener('click', async function() {
            if (!area) return;
            btn.disabled = true;
            try {
                var res = await window.api.saveUserProfile({ profile_md: area.value || '' });
                if (res && res.success) {
                    area.value = res.profile_md || '';
                    _updateProfileCount();
                    _setProfileStatus(window.t('settings.profileSaved'));
                } else {
                    _setProfileStatus(window.t('settings.profileSaveFailed', { message: (res && res.message) || '' }));
                }
            } catch (e) {
                _setProfileStatus(window.t('settings.profileSaveFailed', { message: (e as Error).message || String(e) }));
            } finally {
                btn.disabled = false;
            }
        });
    }
    var clearBtn = document.getElementById('settings-user-profile-clear') as HTMLButtonElement | null;
    if (clearBtn && !clearBtn.dataset.bound) {
        const btnClear: HTMLButtonElement = clearBtn;
        btnClear.dataset.bound = '1';
        btnClear.addEventListener('click', async function() {
            btnClear.disabled = true;
            try {
                var res = await window.api.saveUserProfile({ profile_md: '' });
                if (res && res.success) {
                    if (area) area.value = '';
                    _updateProfileCount();
                    _setProfileStatus(window.t('settings.profileCleared'));
                } else {
                    _setProfileStatus(window.t('settings.profileSaveFailed', { message: (res && res.message) || '' }));
                }
            } catch (e) {
                _setProfileStatus(window.t('settings.profileSaveFailed', { message: (e as Error).message || String(e) }));
            } finally {
                btnClear.disabled = false;
            }
        });
    }
}

function _updateDenseWeightHint() {
    var denseEl = document.getElementById('settings-rag-dense-weight') as HTMLInputElement | null;
    var hintEl = document.getElementById('settings-rag-dense-weight-hint');
    if (!denseEl || !hintEl) return;
    var densePct = parseInt(denseEl.value, 10);
    if (isNaN(densePct)) densePct = 70;
    densePct = Math.max(0, Math.min(100, densePct));
    var sparsePct = 100 - densePct;
    hintEl.textContent = window.t('settings.ragDenseWeightHint', {
        dense: densePct,
        sparse: sparsePct
    });
}

function _readRagAdvancedConfig(): Record<string, any> {
    var config = _readRagPresetFromForm();
    config.rag_dense_weight = Math.max(0, Math.min(1, config.rag_dense_weight));
    return config;
}

function saveRagAdvancedConfig() {
    _updateDenseWeightHint();
    return saveAssistantUiConfig(_readRagAdvancedConfig());
}

async function refreshComponentsStatus() {
    if (!window.api || !window.api.getComponentsStatus) return;
    var statusEl = document.getElementById('settings-component-rag-status');
    var installBtn = document.getElementById('settings-component-rag-install') as HTMLButtonElement | null;
    var removeBtn = document.getElementById('settings-component-rag-remove') as HTMLButtonElement | null;
    if (!statusEl) return;
    try {
        var result = await window.api.getComponentsStatus();
        var components = (result && result.components) || [];
        var rag = components.find(function(c: any) { return c.id === 'rag'; });
        if (!rag) {
            statusEl.textContent = window.t('common.unknownError');
            return;
        }
        statusEl.className = 'settings-component-badge';
        if (rag.installed) {
            statusEl.textContent = window.t('settings.componentInstalled');
            statusEl.classList.add('is-ok');
        } else if (rag.user_removed) {
            statusEl.textContent = window.t('settings.componentRemovedByUser');
            statusEl.classList.add('is-warn');
        } else {
            statusEl.textContent = window.t('settings.componentNotInstalled');
        }
        if (installBtn) installBtn.disabled = !!rag.installed;
        if (removeBtn) removeBtn.disabled = !rag.installed;
    } catch (e) {
        statusEl.textContent = (e as Error).message || String(e);
    }
}

function _showComponentMsg(text: any, isError: any) {
    var msgEl = document.getElementById('settings-component-rag-msg');
    if (!msgEl) return;
    msgEl.textContent = text;
    msgEl.style.display = 'block';
    msgEl.style.color = isError ? 'var(--danger, #c0392b)' : 'var(--text-muted)';
}

async function installRagComponent() {
    if (!window.api || !window.api.installComponent) return;
    var installBtn = document.getElementById('settings-component-rag-install') as HTMLButtonElement | null;
    if (installBtn) installBtn.disabled = true;
    _showComponentMsg(window.t('settings.componentInstalling'), false);
    try {
        await window.api.installComponent({ id: 'rag' });
    } catch (e) {
        _showComponentMsg(window.t('settings.componentInstallFailed', { message: (e as Error).message }), true);
        if (installBtn) installBtn.disabled = false;
    }
}

async function removeRagComponent() {
    if (!window.confirm(window.t('settings.componentRemoveConfirm'))) return;
    if (!window.api || !window.api.uninstallComponent) return;
    var removeBtn = document.getElementById('settings-component-rag-remove') as HTMLButtonElement | null;
    if (removeBtn) removeBtn.disabled = true;
    try {
        var result = await window.api.uninstallComponent({ id: 'rag' });
        if (result && result.success) {
            _showComponentMsg(window.t('settings.componentRemoveDone'), false);
            var ragEl = document.getElementById('settings-assistant-rag-enabled') as HTMLInputElement | null;
            if (ragEl) {
                ragEl.checked = false;
                updateRagIndexCardVisibility(false);
            }
            await refreshComponentsStatus();
        } else {
            _showComponentMsg(window.t('settings.componentRemoveFailed', {
                message: (result && result.message) || window.t('common.unknownError')
            }), true);
            if (removeBtn) removeBtn.disabled = false;
        }
    } catch (e) {
        _showComponentMsg(window.t('settings.componentRemoveFailed', { message: (e as Error).message }), true);
        if (removeBtn) removeBtn.disabled = false;
    }
}

async function refreshRagIndexStatus() {
    var statusEl = document.getElementById('settings-assistant-index-status');
    if (!statusEl || !window.api || !window.api.ragIndexStatus) return;
    try {
        var result = await window.api.ragIndexStatus();
        if (!result || !result.success) {
            statusEl.textContent = window.t('assistant.indexStatusError', {
                message: (result && result.message) || window.t('common.unknownError')
            });
            return;
        }
        if (!result.enabled) {
            statusEl.textContent = window.t('assistant.indexStatusDisabled');
            return;
        }
        if (!result.built) {
            statusEl.textContent = window.t('assistant.indexStatusNotBuilt');
            return;
        }
        var when = result.mtime ? new Date(result.mtime * 1000).toLocaleString() : '';
        statusEl.textContent = window.t('assistant.indexStatusBuilt', {
            files: result.file_count || 0,
            chunks: result.chunk_count || 0,
            when: when
        });
    } catch (e) {
        if (statusEl) statusEl.textContent = window.t('assistant.indexStatusError', { message: (e as Error).message || String(e) });
    }
}

function updateRagIndexCardVisibility(ragEnabled: any) {
    var advancedCard = document.getElementById('settings-rag-advanced-card');
    if (advancedCard) {
        advancedCard.style.display = ragEnabled ? '' : 'none';
    }
    // 索引卡始终可见：它现在位于「RAG 组件、索引存储」维护页，
    // RAG 未开启时用状态文字 + 禁用的重建按钮提示，而不是整张藏掉。
    var rebuildBtn = document.getElementById('settings-assistant-rebuild-index-btn') as HTMLButtonElement | null;
    if (rebuildBtn) rebuildBtn.disabled = !ragEnabled;
}

function _estimateIndexTime() {
    var files = (window.AppState && window.AppState.files) ? window.AppState.files.length : 0;
    var seconds = files > 0 ? Math.max(10, files * 0.5) : 60;
    if (seconds < 60) {
        var s = Math.ceil(seconds);
        return window.t ? window.t('settings.estimateSeconds', { count: s }) : s + '秒';
    }
    var m = Math.ceil(seconds / 60);
    return window.t ? window.t('settings.estimateMinutes', { count: m }) : m + '分钟';
}

function _formatStorageBytes(bytes: any) {
    var n = Number(bytes);
    if (!isFinite(n) || n <= 0) return window.t('settings.storageEmpty');
    if (n < 1024) return Math.round(n) + ' B';
    if (n < 1024 * 1024) return (n / 1024).toFixed(1) + ' KB';
    if (n < 1024 * 1024 * 1024) return (n / (1024 * 1024)).toFixed(1) + ' MB';
    return (n / (1024 * 1024 * 1024)).toFixed(2) + ' GB';
}

function _storageSizeEl(id: any) {
    if (id === 'hf_hub') return document.getElementById('settings-storage-hf-hub-size');
    if (id === 'fastembed') return document.getElementById('settings-storage-fastembed-size');
    if (id === 'index') return document.getElementById('settings-storage-index-size');
    return null;
}

function _storageClearBtn(id: any) {
    if (id === 'hf_hub') return document.getElementById('settings-storage-clear-hf-hub') as HTMLButtonElement | null;
    if (id === 'fastembed') return document.getElementById('settings-storage-clear-fastembed') as HTMLButtonElement | null;
    if (id === 'index') return document.getElementById('settings-storage-clear-index') as HTMLButtonElement | null;
    return null;
}

function _showStorageMsg(text: any, isError: any) {
    var msgEl = document.getElementById('settings-storage-msg');
    if (!msgEl) return;
    msgEl.textContent = text || '';
    msgEl.style.display = text ? 'block' : 'none';
    msgEl.style.color = isError ? 'var(--danger, #c0392b)' : 'var(--text-muted)';
}

function _applyStorageUsage(result: any) {
    var items = (result && result.items) || [];
    var byId: Record<string, any> = {};
    items.forEach(function(item: any) {
        if (item && item.id) byId[item.id] = item;
    });
    ['hf_hub', 'fastembed', 'index'].forEach(function(id) {
        var item = byId[id] || { bytes: 0 };
        var sizeEl = _storageSizeEl(id);
        if (sizeEl) sizeEl.textContent = _formatStorageBytes(item.bytes);
        var btn = _storageClearBtn(id);
        if (btn) btn.disabled = !item.bytes;
    });
    var totalEl = document.getElementById('settings-storage-total');
    if (totalEl) {
        totalEl.textContent = window.t('settings.storageTotal', {
            size: _formatStorageBytes(result && result.total_bytes),
        });
    }
}

export async function refreshStorageUsage() {
    if (!window.api || !window.api.getStorageUsage) return;
    try {
        var result = await window.api.getStorageUsage();
        if (!result || !result.success) {
            _showStorageMsg(window.t('settings.storageUnavailable'), true);
            return;
        }
        _applyStorageUsage(result);
        if (result.purged_stale_bytes > 0) {
            _showStorageMsg(window.t('settings.storageStalePurged', {
                size: _formatStorageBytes(result.purged_stale_bytes),
            }), false);
        }
    } catch (e) {
        _showStorageMsg(window.t('settings.storageUnavailable'), true);
    }
}

async function clearStorageTarget(target: any) {
    if (!window.api || !window.api.clearStorage) return;
    var sizeEl = _storageSizeEl(target);
    var sizeText = sizeEl ? sizeEl.textContent : window.t('settings.storageEmpty');
    var confirmKey = target === 'index' ? 'settings.storageClearIndexConfirm' : 'settings.storageClearModelsConfirm';
    if (!window.confirm(window.t(confirmKey, { size: sizeText || window.t('settings.storageEmpty') }))) return;
    var btn = _storageClearBtn(target);
    if (btn) btn.disabled = true;
    try {
        var result = await window.api.clearStorage([target]);
        if (!result || !result.success) {
            _showStorageMsg(window.t('settings.storageClearFailed', {
                message: (result && result.message) || window.t('common.unknownError'),
            }), true);
            if (btn) btn.disabled = false;
            return;
        }
        _applyStorageUsage(result);
        _showStorageMsg(window.t('settings.storageClearDone', {
            size: _formatStorageBytes(result.freed_bytes),
        }), false);
        if (target === 'index') {
            refreshRagIndexStatus();
        }
    } catch (e) {
        _showStorageMsg(window.t('settings.storageClearFailed', { message: (e as Error).message || String(e) }), true);
        if (btn) btn.disabled = false;
    }
}

function _bindStorageControls() {
    var mapping: Record<string, string> = {
        'settings-storage-clear-hf-hub': 'hf_hub',
        'settings-storage-clear-fastembed': 'fastembed',
        'settings-storage-clear-index': 'index',
    };
    Object.keys(mapping).forEach(function(id) {
        var el = document.getElementById(id);
        if (!el || el.dataset.bound) return;
        el.dataset.bound = '1';
        el.addEventListener('click', function() {
            clearStorageTarget(mapping[id]);
        });
    });
}

var RAG_PRESETS: Record<string, any> = {
    fast: {
        rag_hyde_enabled: false, rag_hyde_threshold: 0.33,
        rag_rerank_enabled: false, rag_rerank_skip_score: 0.75,
        rag_dense_weight: 0.6, rag_top_k: 4,
    },
    balanced: {
        rag_hyde_enabled: true, rag_hyde_threshold: 0.33,
        rag_rerank_enabled: true, rag_rerank_skip_score: 0.75,
        rag_dense_weight: 0.7, rag_top_k: 5,
    },
    deep: {
        rag_hyde_enabled: true, rag_hyde_threshold: 0.30,
        rag_rerank_enabled: true, rag_rerank_skip_score: 0.60,
        rag_dense_weight: 0.75, rag_top_k: 8,
    },
};

function _readRagPresetFromForm(): Record<string, any> {
    var denseEl = document.getElementById('settings-rag-dense-weight') as HTMLInputElement | null;
    var densePct = denseEl ? parseInt(denseEl.value, 10) : 70;
    if (isNaN(densePct)) densePct = 70;
    // 这两个键已无表单控件（只由预设写入），必须沿用已保存值，
    // 否则任何一次整表保存都会把「深度」档打回硬默认。
    var saved = window.uiConfig || {};
    var hydeEl = document.getElementById('settings-rag-hyde-threshold') as HTMLInputElement | null;
    var skipEl = document.getElementById('settings-rag-rerank-skip-score') as HTMLInputElement | null;
    return {
        rag_hyde_enabled: (document.getElementById('settings-rag-hyde-enabled') as HTMLInputElement | null)?.checked !== false,
        rag_hyde_threshold: parseFloat(hydeEl?.value || '') || saved.rag_hyde_threshold || 0.33,
        rag_rerank_enabled: (document.getElementById('settings-rag-rerank-enabled') as HTMLInputElement | null)?.checked !== false,
        rag_rerank_skip_score: parseFloat(skipEl?.value || '') || saved.rag_rerank_skip_score || 0.75,
        rag_dense_weight: densePct / 100,
        rag_top_k: parseInt(((document.getElementById('settings-rag-top-k') as HTMLInputElement | null)?.value) || '', 10) || 5,
        rag_onnx_threads: parseInt(((document.getElementById('settings-rag-onnx-threads') as HTMLSelectElement | null)?.value) || '0', 10) || 0,
    };
}

function _syncRagPresetButtons() {
    var row = document.getElementById('settings-rag-preset-row');
    if (!row) return;
    var current = _readRagPresetFromForm();
    // 只比对仍在表单上的可见键（已删输入框的 threshold/skip 由预设直接入库，不参与匹配）
    var visibleKeys = ['rag_hyde_enabled', 'rag_rerank_enabled', 'rag_dense_weight', 'rag_top_k'];
    var matched = '';
    Object.keys(RAG_PRESETS).forEach(function(name) {
        var preset = RAG_PRESETS[name];
        var ok = visibleKeys.every(function(k) {
            return Math.abs((current[k] || 0) - (preset[k] || 0)) < 1e-9;
        });
        if (ok) matched = name;
    });
    var buttons = row.querySelectorAll('.rag-preset-btn');
    buttons.forEach(function(btn: any) {
        btn.classList.toggle('is-active', btn.dataset.ragPreset === matched);
    });
}

function applyRagPreset(name: string) {
    var preset = RAG_PRESETS[name];
    if (!preset) return;
    var denseEl = document.getElementById('settings-rag-dense-weight') as HTMLInputElement | null;
    if (denseEl) denseEl.value = String(Math.round((preset.rag_dense_weight || 0.7) * 100));
    var hydeEl = document.getElementById('settings-rag-hyde-enabled') as HTMLInputElement | null;
    if (hydeEl) hydeEl.checked = preset.rag_hyde_enabled !== false;
    var hydeThresholdEl = document.getElementById('settings-rag-hyde-threshold') as HTMLInputElement | null;
    if (hydeThresholdEl) hydeThresholdEl.value = String(preset.rag_hyde_threshold != null ? preset.rag_hyde_threshold : 0.33);
    var rerankEl = document.getElementById('settings-rag-rerank-enabled') as HTMLInputElement | null;
    if (rerankEl) rerankEl.checked = preset.rag_rerank_enabled !== false;
    var rerankSkipEl = document.getElementById('settings-rag-rerank-skip-score') as HTMLInputElement | null;
    if (rerankSkipEl) rerankSkipEl.value = String(preset.rag_rerank_skip_score != null ? preset.rag_rerank_skip_score : 0.75);
    var topKEl = document.getElementById('settings-rag-top-k') as HTMLInputElement | null;
    if (topKEl) topKEl.value = String(preset.rag_top_k != null ? preset.rag_top_k : 5);
    _updateDenseWeightHint();
    _syncRagPresetButtons();
    // 预设值直接入库（含已从表单移除的 threshold/skip，避免重读表单丢失）
    var toSave = _readRagPresetFromForm();
    Object.keys(preset).forEach(function(k) {
        if (preset[k] !== undefined) toSave[k] = preset[k];
    });
    saveAssistantUiConfig(toSave);
}

function _bindRagAdvancedControls() {
    var presetRow = document.getElementById('settings-rag-preset-row');
    if (presetRow && !presetRow.dataset.bound) {
        presetRow.dataset.bound = '1';
        presetRow.querySelectorAll('.rag-preset-btn').forEach(function(btn) {
            btn.addEventListener('click', function() {
                var name = (btn as HTMLElement).dataset.ragPreset;
                if (name) applyRagPreset(name);
            });
        });
    }

    var denseEl = document.getElementById('settings-rag-dense-weight');
    if (denseEl && !denseEl.dataset.bound) {
        denseEl.dataset.bound = '1';
        denseEl.addEventListener('input', function() {
            _updateDenseWeightHint();
        });
        denseEl.addEventListener('change', function() {
            _syncRagPresetButtons();
            saveRagAdvancedConfig();
        });
    }

    [
        'settings-rag-hyde-enabled',
        'settings-rag-rerank-enabled',
        'settings-rag-top-k',
    ].forEach(function(id) {
        var el = document.getElementById(id);
        if (!el || el.dataset.bound) return;
        el.dataset.bound = '1';
        el.addEventListener('change', function() {
            _syncRagPresetButtons();
            saveRagAdvancedConfig();
        });
    });
}

export function initRagSettings() {
    _bindExtraWorkspaceControls();
    const ragEl = document.getElementById('settings-assistant-rag-enabled') as HTMLInputElement | null;
    if (ragEl && !ragEl.dataset.bound) {
        ragEl.dataset.bound = '1';
        ragEl.addEventListener('change', function() {
            var enabled = ragEl.checked;
            updateRagIndexCardVisibility(enabled);
            saveAssistantUiConfig({ rag_enabled: enabled });
            if (enabled) {
                refreshRagIndexStatus();
            } else {
                var statusEl = document.getElementById('settings-assistant-index-status');
                if (statusEl) statusEl.textContent = window.t('assistant.indexStatusDisabled');
            }
        });
    }

    const webSearchEl = document.getElementById('settings-rag-web-search-enabled') as HTMLInputElement | null;
    if (webSearchEl && !webSearchEl.dataset.bound) {
        webSearchEl.dataset.bound = '1';
        webSearchEl.addEventListener('change', function() {
            saveAssistantUiConfig({ rag_web_search_enabled: webSearchEl.checked });
        });
    }

    const criticEl = document.getElementById('settings-answer-critic-enabled') as HTMLInputElement | null;
    if (criticEl && !criticEl.dataset.bound) {
        criticEl.dataset.bound = '1';
        criticEl.addEventListener('change', function() {
            saveAssistantUiConfig({ answer_eval_critic_enabled: criticEl.checked });
        });
    }

    bindUserProfileEditor();

    if (!window.__componentInstallBound) {
        window.__componentInstallBound = true;
        document.addEventListener('component_installed', function(e: any) {
            var data = e.detail || {};
            if (data.id !== 'rag') return;
            if (data.success) {
                _showComponentMsg(window.t('settings.componentInstallDone'), false);
            } else {
                _showComponentMsg(window.t('settings.componentInstallFailed', {
                    message: data.message || window.t('common.unknownError')
                }), true);
            }
            refreshComponentsStatus();
        });
    }

    var ragInstallBtn = document.getElementById('settings-component-rag-install');
    if (ragInstallBtn && !ragInstallBtn.dataset.bound) {
        ragInstallBtn.dataset.bound = '1';
        ragInstallBtn.addEventListener('click', installRagComponent);
    }
    var ragRemoveBtn = document.getElementById('settings-component-rag-remove');
    if (ragRemoveBtn && !ragRemoveBtn.dataset.bound) {
        ragRemoveBtn.dataset.bound = '1';
        ragRemoveBtn.addEventListener('click', removeRagComponent);
    }

    _bindRagAdvancedControls();
    _bindStorageControls();

    var rebuildBtn = document.getElementById('settings-assistant-rebuild-index-btn');
    if (rebuildBtn && !rebuildBtn.dataset.bound) {
        rebuildBtn.dataset.bound = '1';
        rebuildBtn.addEventListener('click', function() {
            var statusEl = document.getElementById('settings-assistant-rebuild-status');
            var progressWrap = document.getElementById('settings-assistant-rebuild-progress');
            var progressFill = document.getElementById('settings-assistant-rebuild-progress-fill');
            var progressText = document.getElementById('settings-assistant-rebuild-progress-text');
            if (statusEl) {
                statusEl.textContent = window.t('assistant.indexBuilding', { estimate: _estimateIndexTime() });
                statusEl.style.display = 'block';
            }
            if (progressWrap) progressWrap.style.display = 'block';
            if (progressFill) progressFill.style.width = '0%';
            if (progressText) progressText.textContent = '0%';
            if (window.AssistantModule && window.AssistantModule.rebuildIndex) {
                window.AssistantModule.rebuildIndex();
            } else if (window.api && window.api.ragRebuildIndex) {
                window.api.ragRebuildIndex().catch(function(err) {
                    if (statusEl) {
                        statusEl.textContent = window.t('assistant.indexRequestFailed', {
                            message: err.message || String(err)
                        });
                        statusEl.style.display = 'block';
                    }
                });
            }
        });
    }

    // Listen for index progress events to update the settings UI bar
    if (!window.__ragIndexProgressBound) {
        window.__ragIndexProgressBound = true;
        document.addEventListener('rag-index-progress', function(e: any) {
            var data = e.detail || {};
            var progressWrap = document.getElementById('settings-assistant-rebuild-progress');
            var progressFill = document.getElementById('settings-assistant-rebuild-progress-fill');
            var progressText = document.getElementById('settings-assistant-rebuild-progress-text');
            if (progressWrap) progressWrap.style.display = 'block';
            if (progressFill) progressFill.style.width = (data.percent || 0) + '%';
            if (progressText) {
                progressText.textContent = window.t('assistant.indexProgress', {
                    percent: data.percent || 0,
                    message: data.message || ''
                });
            }
        });
        document.addEventListener('rag_index_built', function(e: any) {
            var data = e.detail || {};
            var progressWrap = document.getElementById('settings-assistant-rebuild-progress');
            var statusEl = document.getElementById('settings-assistant-rebuild-status');
            if (progressWrap) progressWrap.style.display = 'none';
            if (data.success) {
                if (statusEl) statusEl.textContent = window.t('assistant.indexBuildDone', { count: data.chunk_count || 0 });
            } else {
                if (statusEl) statusEl.textContent = window.t('assistant.indexBuildFailed', { message: data.message || '' });
            }
            refreshRagIndexStatus();
        });
    }
}
