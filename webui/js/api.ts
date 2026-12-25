/**
 * api.ts —— 前端与 Python sidecar 的 RPC 门面（从 api.js 渐进迁移到 TS）。
 * 运行时语义与迁移前一致：配置化注册 + 特殊 API（对话框/窗口/分页预览）。
 */
(function() { 'use strict';

var _isTauri: boolean | null = null;
var _isTauriChecked = false;

function checkIsTauri(): boolean | null {
    if (_isTauriChecked) return _isTauri;
    _isTauriChecked = true;
    _isTauri = typeof window !== 'undefined' && !!(window.__TAURI_INTERNALS__ || window.__TAURI__);
    return _isTauri;
}

function getTauriInvoke(): TauriInvokeFn | null {
    if (window.__TAURI__) {
        if (typeof window.__TAURI__.invoke === 'function') return window.__TAURI__.invoke;
        if (window.__TAURI__.core && typeof window.__TAURI__.core.invoke === 'function') return window.__TAURI__.core.invoke;
        if (window.__TAURI__.ipc && typeof window.__TAURI__.ipc.invoke === 'function') return window.__TAURI__.ipc.invoke;
    }
    if (window.__TAURI_INTERNALS__) {
        if (typeof window.__TAURI_INTERNALS__.invoke === 'function') return window.__TAURI_INTERNALS__.invoke;
        if (window.__TAURI_INTERNALS__.ipc && typeof window.__TAURI_INTERNALS__.ipc.invoke === 'function') return window.__TAURI_INTERNALS__.ipc.invoke;
    }
    return null;
}

function getTauriEventAPI(): TauriEventApi | null {
    if (window.__TAURI__ && window.__TAURI__.event) return window.__TAURI__.event;
    if (window.__TAURI_INTERNALS__ && window.__TAURI_INTERNALS__.event) return window.__TAURI_INTERNALS__.event;
    return null;
}

var _pyCallRetries = 2;
var _pyCallRetryDelayMs = 300;

function _isRetryableError(e: unknown): boolean {
    if (!e) return false;
    var msg = String((e as { message?: unknown } | null)?.message || e).toLowerCase();
    // 仅限明确的传输层错误；宽泛关键字（如 invoke）会把业务错误也纳入重试，
    // 叠加断管重发可能导致请求重复执行
    return msg.indexOf('aborted') !== -1 ||
        msg.indexOf('cancelled') !== -1 ||
        msg.indexOf('canceled') !== -1 ||
        msg.indexOf('broken pipe') !== -1 ||
        msg.indexOf('tauri invoke not available') !== -1 ||
        msg.indexOf('not running in tauri') !== -1 ||
        msg.indexOf('sidecar') !== -1;
}

function _translateError(e: unknown): Error {
    var msg = String((e as { message?: unknown } | null)?.message || e);
    var lower = msg.toLowerCase();
    if (msg.indexOf('Not running in Tauri') !== -1) {
        return new Error('应用未在 Tauri 环境中运行');
    }
    if (msg.indexOf('Tauri invoke not available') !== -1) {
        return new Error('Tauri 调用接口不可用，请重启应用');
    }
    if (lower.indexOf('timeout') !== -1 || lower.indexOf('timed out') !== -1) {
        return new Error('请求超时，请稍后重试');
    }
    if (lower.indexOf('sidecar') !== -1 || lower.indexOf('python') !== -1) {
        return new Error('后端服务暂时不可用，请重启应用');
    }
    return e as Error;
}

async function pyCall(method: string, params?: Record<string, unknown>, options?: { noRetry?: boolean }): Promise<RpcResult> {
    if (!checkIsTauri()) {
        throw _translateError(new Error('Not running in Tauri'));
    }
    var invoke = getTauriInvoke();
    if (!invoke) throw _translateError(new Error('Tauri invoke not available'));

    var opts = options || {};
    var retries = opts.noRetry ? 0 : _pyCallRetries;
    var lastError: unknown = null;
    for (var attempt = 0; attempt <= retries; attempt++) {
        try {
            var result = await invoke('py_call', {
                method: method,
                params: params || {}
            });
            return result;
        } catch (e) {
            lastError = e;
            if (attempt < retries && _isRetryableError(e)) {
                console.warn('[API] pyCall retry:', method, attempt + 1, e);
                await new Promise(function(resolve) { setTimeout(resolve, _pyCallRetryDelayMs * (attempt + 1)); });
                continue;
            }
            console.error('[API] pyCall error:', method, e);
            throw _translateError(e);
        }
    }
    throw _translateError(lastError);
}

var PREVIEW_RAW_SLICE_CHUNK_BYTES = 384 * 1024;

function b64Utf8Decode(b64: string): string {
    return window.b64DecodeUtf8(b64);
}

function concatUint8(chunks: Uint8Array[]): Uint8Array {
    var len = 0;
    chunks.forEach(function(chunk) {
        len += chunk.length;
    });
    var out = new Uint8Array(len);
    var off = 0;
    chunks.forEach(function(chunk) {
        out.set(chunk, off);
        off += chunk.length;
    });
    return out;
}

function hydrateSemanticPreviewRpc(result: RpcResult): RpcResult {
    if (!result || !result.success) return result;
    if (
        result.preview_delivery === 'semantic_b64'
        || (result.transport === 'base64_utf8' && result.content_b64)
    ) {
        result.content = b64Utf8Decode(result.content_b64);
        return result;
    }
    return result;
}

async function assembleRawSlicesAsUtf8Preview(path: string, totalByteSize?: number): Promise<string> {
    var total = typeof totalByteSize === 'number' ? totalByteSize : 0;
    if (total < 1) return '';
    var parts: Uint8Array[] = [];
    var off = 0;
    while (off < total) {
        var want = Math.min(PREVIEW_RAW_SLICE_CHUNK_BYTES, total - off);
        var slice = await pyCall('read_preview_raw_slice', {
            path: path,
            byte_offset: off,
            byte_limit: want
        });
        if (!slice || !slice.success) {
            throw new Error((slice && (slice.message || slice.error)) || '分页预览读取失败');
        }
        parts.push(sliceChunkToUint8(slice.chunk_b64 || ''));
        off = typeof slice.next_byte_offset === 'number' ? slice.next_byte_offset : off + parts[parts.length - 1].length;
        if (slice.done) break;
        if (off >= total) break;
    }
    var merged = concatUint8(parts);
    return new TextDecoder('utf-8').decode(merged);
}

function sliceChunkToUint8(b64: string): Uint8Array {
    return window.b64ToUint8(b64);
}

// ---------------------------------------------------------------------------
// 特殊 API 函数：涉及 Tauri 原生对话框 / 多步逻辑 / 分页预览，无法配置化生成
// ---------------------------------------------------------------------------

async function openWorkspace(): Promise<RpcResult> {
    if (!checkIsTauri()) {
        throw new Error('必须在 Tauri 环境中运行');
    }
    var invoke = _requireTauriInvoke();
    var folder = await invoke('open_folder_dialog');
    if (folder) {
        var pyResult = await pyCall('set_workspace_path', { path: String(folder) });
        if (pyResult && pyResult.success) {
            await invoke('set_workspace_path', { path: String(folder) });
        }
        return pyResult || { success: false, message: '设置工作区失败' };
    }
    return { success: false, message: '未选择文件夹' };
}

function _requireTauriInvoke(): TauriInvokeFn {
    var invoke = getTauriInvoke();
    if (!invoke) throw new Error('Tauri invoke not available');
    return invoke;
}

async function getThemePreference(): Promise<string> {
    const cfg = await pyCall('get_ui_config');
    return (cfg && cfg.theme_preference) || 'system';
}

async function saveThemePreference(theme: string): Promise<RpcResult> {
    return pyCall('save_ui_config', { theme_preference: theme }, { noRetry: true });
}

async function getWorkspaceStatus(): Promise<RpcResult> {
    var result = await pyCall('get_workspace_status');
    if (result && result.is_set && checkIsTauri()) {
        await _requireTauriInvoke()('set_workspace_path', { path: result.workspace_path });
    }
    return result;
}


async function addFiles(): Promise<string[]> {
    if (!checkIsTauri()) {
        throw new Error('必须在 Tauri 环境中运行');
    }
    var files = await _requireTauriInvoke()('open_file_dialog');
    return files || [];
}

async function importFilesToWorkspace(): Promise<RpcResult> {
    if (!checkIsTauri()) {
        throw new Error('必须在 Tauri 环境中运行');
    }
    var files = await _requireTauriInvoke()('open_file_dialog');
    if (!files || files.length === 0) return { cancelled: true };
    return pyCall('import_files', { files: files });
}

async function browseFolder(): Promise<string> {
    if (!checkIsTauri()) {
        throw new Error('必须在 Tauri 环境中运行');
    }
    var folder = await _requireTauriInvoke()('open_folder_dialog');
    return folder || '';
}

async function openArchiveDialog(): Promise<RpcResult> {
    if (!checkIsTauri()) {
        throw new Error('必须在 Tauri 环境中运行');
    }
    return await _requireTauriInvoke()('open_archive_dialog');
}

async function getFilePreview(path: string): Promise<RpcResult> {
    var raw = await pyCall('get_file_preview', { path: path });
    if (!raw || !raw.success) return raw;

    if (raw.preview_delivery === 'raw_slices') {
        try {
            var total = raw.total_byte_size != null ? raw.total_byte_size : raw.file_size;
            var text = await assembleRawSlicesAsUtf8Preview(path, total);
            return {
                success: true,
                type: raw.type || 'markdown',
                preview_delivery: 'semantic_b64',
                file_name: raw.file_name,
                file_size: typeof total === 'number' ? total : undefined,
                content: text
            };
        } catch (e) {
            console.error('[API] chunk preview failed, falling back:', e);
            var fallback = await pyCall('get_file_preview', { path: path, force_semantic_preview: true });
            return hydrateSemanticPreviewRpc(fallback);
        }
    }

    return hydrateSemanticPreviewRpc(raw);
}

// ---------------------------------------------------------------------------
// 独立窗口：直接调用 Tauri 窗口 API，不走 pyCall
// ---------------------------------------------------------------------------

async function openFileInNewWindow(path: string, name?: string): Promise<RpcResult> {
    if (checkIsTauri()) {
        var invoke = getTauriInvoke();
        if (invoke) {
            return invoke('open_file_in_new_window', { path: path, name: name || null });
        }
    }
    console.error('[API] Not running in Tauri');
    throw new Error('Not running in Tauri');
}

// ---------------------------------------------------------------------------
// 配置化 API 注册：消除重复的 "定义异步函数 → 调用 pyCall → 返回结果" 模式
//
// 每项定义：
//   name   —— 暴露到 window.api 上的方法名
//   method —— 对应的 Python sidecar RPC 方法名
//   params —— 可选，将函数入参映射为 pyCall 参数对象的函数；省略则传 {}
// ---------------------------------------------------------------------------

interface ApiDef {
    name: string;
    method: string;
    params?: (...args: any[]) => Record<string, unknown>;
    write?: boolean;
}

type GeneratedApiFn = (...args: any[]) => Promise<RpcResult>;

function createApiFunction(def: ApiDef): GeneratedApiFn {
    return async function(this: unknown, ...args: any[]) {
        var params = def.params ? def.params.apply(null, args) : {};
        return pyCall(def.method, params, { noRetry: !!def.write });
    };
}

var API_DEFS: ApiDef[] = [
    // ---- 工作区 / 主题 / 标签 ----
    { name: 'getWorkspaceTree', method: 'get_workspace_tree' },
    { name: 'getTopicTree', method: 'get_topic_tree' },
    { name: 'topicMeta', method: 'topic_meta', params: function(topic) { return { topic: topic }; } },
    { name: 'createTopic', method: 'create_topic', params: function(name, parent) { return { name: name, parent: parent || '' }; }, write: true },
    { name: 'createNoteFromDraft', method: 'create_note_from_draft', params: function(title, topic, content, extra) { var out: Record<string, unknown> = { title: title, topic: topic || '', content: content || '' }; if (extra && typeof extra === 'object') { if (extra.archive_qa) out.archive_qa = true; if (Array.isArray(extra.qa_citations)) out.qa_citations = extra.qa_citations; } return out; }, write: true },
    { name: 'getAllPending', method: 'get_all_pending' },
    { name: 'retryCascadeTopic', method: 'retry_cascade_topic', params: function(topic) { return { topic: topic }; }, write: true },
    { name: 'retryAllCascadeFailures', method: 'retry_all_cascade_failures', params: function() { return {}; }, write: true },
    { name: 'dismissCascadeFailure', method: 'dismiss_cascade_failure', params: function(topic) { return { topic: topic }; }, write: true },
    { name: 'retryConvertFile', method: 'retry_convert_file', params: function(file) { return { file: file }; }, write: true },
    { name: 'dismissConvertFailure', method: 'dismiss_convert_failure', params: function(file) { return { file: file }; }, write: true },
    { name: 'retrySemanticMaterialize', method: 'retry_semantic_materialize', params: function(kind, id) { return { target_kind: kind || '', target_id: id || '' }; }, write: true },
    { name: 'dismissSemanticMaterializeFailure', method: 'dismiss_semantic_materialize_failure', params: function(kind, id) { return { target_kind: kind || '', target_id: id || '' }; }, write: true },
    { name: 'getDashboardStatus', method: 'get_dashboard_status' },
    { name: 'resolveTopic', method: 'resolve_topic', params: function(filePath, topic) { return { file_path: filePath, topic: topic }; }, write: true },
    { name: 'keepNoteInTopic', method: 'keep_note_in_topic', params: function(filePath, currentTopic, suggestedTopic) { return { file_path: filePath, current_topic: currentTopic, suggested_topic: suggestedTopic }; }, write: true },
    { name: 'applyTopicPlacementThreshold', method: 'apply_topic_placement_threshold', params: function() { return {}; }, write: true },
    { name: 'mergeDuplicateTopics', method: 'merge_duplicate_topics', params: function() { return {}; }, write: true },
    { name: 'deleteTopic', method: 'delete_topic', params: function(topicName) { return { topic_name: topicName }; }, write: true },
    { name: 'moveFile', method: 'move_file', params: function(filePath, targetFolder) { return { file_path: filePath, target_folder: targetFolder }; }, write: true },

    // ---- 书库 / 阅读器 ----
    { name: 'bookList', method: 'book_list', params: function() { return {}; } },
    { name: 'bookGet', method: 'book_get', params: function(bookId) { return { book_id: bookId }; } },
    { name: 'bookChapter', method: 'book_chapter', params: function(bookId, chapterId) { return { book_id: bookId, chapter_id: chapterId }; } },
    { name: 'bookCreate', method: 'book_create', params: function(payload) { return payload || {}; }, write: true },
    { name: 'bookOutlineGenerate', method: 'book_outline_generate', params: function(bookId) { return { book_id: bookId }; }, write: true },
    { name: 'bookOutlineSave', method: 'book_outline_save', params: function(bookId, toc) { return { book_id: bookId, toc: toc }; }, write: true },
    { name: 'bookGenerateAll', method: 'book_generate_all', params: function(bookId) { return { book_id: bookId }; }, write: true },
    { name: 'bookGenerateChapter', method: 'book_generate_chapter', params: function(bookId, chapterId) { return { book_id: bookId, chapter_id: chapterId }; }, write: true },
    { name: 'bookCancelGeneration', method: 'book_cancel_generation', params: function(bookId) { return { book_id: bookId }; }, write: true },
    { name: 'bookStatus', method: 'book_status', params: function(bookId) { return { book_id: bookId }; } },
    { name: 'bookReview', method: 'book_review', params: function(bookId) { return { book_id: bookId }; }, write: true },
    { name: 'bookPublish', method: 'book_publish', params: function(bookId) { return { book_id: bookId }; }, write: true },
    { name: 'bookChat', method: 'book_chat', params: function(payload) { return payload || {}; } },
    { name: 'bookExportMarkdown', method: 'book_export_markdown', params: function(bookId) { return { book_id: bookId }; }, write: true },

    // ---- 配置 ----
    { name: 'getApiConfig', method: 'get_api_config' },
    { name: 'saveApiConfig', method: 'save_api_config', params: function(cfg) { return cfg; }, write: true },
    { name: 'testApiConfig', method: 'test_api_config', params: function(cfg) { return cfg || {}; } },
    { name: 'getOnboardingStatus', method: 'get_onboarding_status' },
    { name: 'markOnboardingDone', method: 'mark_onboarding_done', params: function() { return {}; }, write: true },
    { name: 'getUiConfig', method: 'get_ui_config' },
    { name: 'saveUiConfig', method: 'save_ui_config', params: function(cfg) { return cfg; }, write: true },
    { name: 'getUserProfile', method: 'get_user_profile' },
    { name: 'saveUserProfile', method: 'save_user_profile', params: function(p) { return p || {}; }, write: true },
    { name: 'getComponentsStatus', method: 'get_components_status' },
    { name: 'installComponent', method: 'install_component', params: function(p) { return p; }, write: true },
    { name: 'uninstallComponent', method: 'uninstall_component', params: function(p) { return p; }, write: true },

    // ---- 下载 / 转换 / 整合 ----
    { name: 'startWebDownload', method: 'start_web_download', params: function(urls, aiAssist, includeImages) { return { urls: urls, ai_assist: aiAssist, include_images: includeImages }; }, write: true },
    { name: 'autoConvertPending', method: 'auto_convert_pending', params: function() { return {}; }, write: true },
    { name: 'refreshLog', method: 'refresh_log' },
    { name: 'onFileSelected', method: 'on_file_selected', params: function(path) { return { path: path }; } },
    { name: 'saveFileContent', method: 'save_file_content', params: function(path, content, extra) { var out: Record<string, unknown> = { path: path, content: content }; if (extra && extra.frontmatter_patch) out.frontmatter_patch = extra.frontmatter_patch; return out; }, write: true },
    { name: 'readFileRaw', method: 'read_file_raw', params: function(path, workspace) { return workspace ? { path: path, workspace: workspace } : { path: path }; } },
    { name: 'importFilesDirect', method: 'import_files', params: function(files) { return { files: files }; }, write: true },
    { name: 'listWatchedFolders', method: 'list_watched_folders', params: function() { return {}; } },
    { name: 'addWatchedFolder', method: 'add_watched_folder', params: function(path, recursive) { return { path: path || '', recursive: !!recursive }; }, write: true },
    { name: 'removeWatchedFolder', method: 'remove_watched_folder', params: function(path) { return { path: path || '' }; }, write: true },
    { name: 'scanWatchedFolder', method: 'scan_watched_folder', params: function(path, recursive) { return { path: path || '', recursive: !!recursive }; }, write: true },

    // ---- 知识图谱 / 链接 ----
    { name: 'getBacklinks', method: 'get_backlinks', params: function(filePath) { return { file_path: filePath }; } },
    { name: 'getLinkStats', method: 'get_link_stats', params: function() { return {}; } },
    { name: 'getGraphData', method: 'get_graph_data', params: function(filter) { return { filter: filter || 'topic' }; } },
    { name: 'getSemanticGraphData', method: 'get_semantic_graph_data', params: function(options) { return options || {}; } },
    { name: 'getSemanticNeighbors', method: 'get_semantic_neighbors', params: function(options) { return options || {}; } },
    { name: 'getSemanticPath', method: 'get_semantic_path', params: function(options) { return options || {}; } },
    { name: 'getSemanticRelationTypes', method: 'get_semantic_relation_types', params: function() { return {}; } },
    { name: 'listSemanticPendingRelations', method: 'list_semantic_pending_relations', params: function(options) { return options || {}; } },
    { name: 'updateSemanticRelationStatus', method: 'update_semantic_relation_status', params: function(relationId, status) { return { relation_id: relationId, status: status }; } },
    { name: 'digestSemanticRelations', method: 'digest_semantic_relations', params: function(options) { return options || {}; }, write: true },
    { name: 'exportSemanticGraph', method: 'export_semantic_graph', params: function(options) { return options || {}; }, write: true },
    { name: 'confirmLink', method: 'confirm_link', params: function(fromPath, toPath) { return { from: fromPath, to: toPath }; }, write: true },
    { name: 'rejectLink', method: 'reject_link', params: function(fromPath, toPath) { return { from: fromPath, to: toPath }; }, write: true },
    { name: 'getSemanticWorkbench', method: 'get_semantic_workbench', params: function(options) { return options || {}; } },
    { name: 'getSemanticDetail', method: 'get_semantic_detail', params: function(kind, id) { return { kind: kind, id: id }; } },
    { name: 'getNoteSemanticContext', method: 'get_note_semantic_context', params: function(path) { return { path: path }; } },
    { name: 'getSemanticObjectWikiPage', method: 'get_semantic_object_wiki_page', params: function(kind, id) { return { kind: kind, id: id }; } },
    { name: 'publishSemanticObjectWikiPage', method: 'publish_semantic_object_wiki_page', params: function(kind, id) { return { kind: kind, id: id }; }, write: true },
    { name: 'getSemanticCompileStatus', method: 'get_semantic_compile_status', params: function() { return {}; } },
    { name: 'getSemanticChanges', method: 'get_semantic_changes', params: function(options) { return options || {}; } },
    { name: 'getTopicBrief', method: 'get_topic_brief', params: function(options) { return options || {}; } },
    { name: 'generateWeeklyBrief', method: 'generate_weekly_brief', params: function(options) { return options || {}; } },
    { name: 'getIndexHealth', method: 'get_index_health', params: function() { return {}; } },
    { name: 'getStorageUsage', method: 'get_storage_usage', params: function() { return {}; } },
    { name: 'clearStorage', method: 'clear_storage', params: function(targets) { return { targets: targets }; }, write: true },
    { name: 'backupWorkspace', method: 'backup_workspace', params: function(options) { return options || {}; }, write: true },
    { name: 'exportNotes', method: 'export_notes', params: function(options) { return options || {}; }, write: true },
    { name: 'restoreWorkspaceBackup', method: 'restore_workspace_backup', params: function(options) { return options || {}; }, write: true },
    { name: 'startSemanticFullCompile', method: 'start_semantic_full_compile', params: function() { return {}; }, write: true },
    { name: 'reviewSemanticEntityQuality', method: 'review_semantic_entity_quality', params: function(id, status) { return { id: id, status: status || 'reviewed' }; }, write: true },
    { name: 'enqueueSemanticEntityQuality', method: 'enqueue_semantic_entity_quality', params: function(id) { return { id: id }; }, write: true },
    { name: 'enqueueCrossKindSemanticMerges', method: 'enqueue_cross_kind_semantic_merges', params: function() { return {}; }, write: true },
    { name: 'resolveCrossKindMerges', method: 'resolve_cross_kind_merges', params: function(dryRun) { return { dry_run: dryRun === true }; }, write: true },
    { name: 'getSemanticEntityMergePreview', method: 'get_semantic_entity_merge_preview', params: function(sourceId, targetId) { return { source_id: sourceId, target_id: targetId }; } },
    { name: 'mergeSemanticEntities', method: 'merge_semantic_entities', params: function(sourceId, targetId) { return { source_id: sourceId, target_id: targetId, confirmed: true }; }, write: true },
    { name: 'getSemanticTopicWikiPage', method: 'get_semantic_topic_wiki_page', params: function(topic) { return { topic: topic }; } },
    { name: 'publishSemanticTopicWikiPage', method: 'publish_semantic_topic_wiki_page', params: function(topic) { return { topic: topic }; }, write: true },
    { name: 'addSemanticEntityAlias', method: 'add_semantic_entity_alias', params: function(id, alias) { return { id: id, alias: alias }; }, write: true },
    { name: 'confirmAllLinks', method: 'confirm_all_links', params: function() { return {}; }, write: true },

    // ---- LLM 改写 ----
    { name: 'llmRewriteStream', method: 'llm_rewrite_stream', params: function(filePath) { return { file_path: filePath }; } },
    { name: 'llmRewriteApply', method: 'llm_rewrite_apply', params: function(filePath, rewrittenText) { return { file_path: filePath, rewritten_text: rewrittenText }; }, write: true },

    // ---- RAG ----
    { name: 'ragChat', method: 'rag_chat', params: function(question, topics, tags, currentFile, options) { var opts = options || {}; return { question: question, topics: topics || null, tags: tags || null, current_file: currentFile || null, history: opts.history || [], session_id: opts.sessionId || '', selection_lookup: !!opts.selectionLookup, selection_route: opts.selectionRoute || 'auto', selection_context: opts.selectionContext || '', force_retry: !!(opts.forceRetry || opts.force_retry) }; } },
    { name: 'chatConversationList', method: 'chat_conversation_list', params: function(options) { var opts = options || {}; return { limit: opts.limit || 0, offset: opts.offset || 0 }; } },
    { name: 'chatConversationGet', method: 'chat_conversation_get', params: function(id, options) { var opts = options || {}; return { id: id, limit: opts.limit || 200, before_seq: opts.before_seq != null ? opts.before_seq : null }; } },
    { name: 'chatConversationRename', method: 'chat_conversation_rename', params: function(id, title) { return { id: id, title: title || '' }; }, write: true },
    { name: 'chatConversationPin', method: 'chat_conversation_pin', params: function(id, pinned) { return { id: id || '', pinned: !!pinned }; }, write: true },
    { name: 'chatConversationDelete', method: 'chat_conversation_delete', params: function(id) { return { id: id || '' }; }, write: true },
    { name: 'chatMessageAppend', method: 'chat_message_append', params: function(message) { return message || {}; }, write: true },
    { name: 'answerFeedbackSubmit', method: 'answer_feedback_submit', params: function(traceId, rating, tags, suggestion, dimensions) { return { trace_id: traceId || '', rating: rating, tags: tags || [], suggestion: suggestion || '', dimensions: dimensions || {} }; }, write: true },
    { name: 'answerFeedbackList', method: 'answer_feedback_list', params: function(traceId, limit) { return { trace_id: traceId || '', limit: limit || 200 }; } },
    { name: 'answerRepairPropose', method: 'answer_repair_propose', params: function(options) { var opts = options || {}; return { min_support: opts.minSupport || 2, max_clusters: opts.maxClusters || 5, dry_run: !!opts.dryRun }; }, write: true },
    { name: 'answerRepairList', method: 'answer_repair_list', params: function() { return {}; } },
    { name: 'answerRepairDecide', method: 'answer_repair_decide', params: function(proposalId, status, note) { return { proposal_id: proposalId || '', status: status || '', note: note || '' }; }, write: true },
    { name: 'ragRebuildIndex', method: 'rag_rebuild_index', params: function(options) { var opts = options || {}; return opts.workspace ? { workspace: opts.workspace } : {}; }, write: true },
    { name: 'ragIndexStatus', method: 'rag_index_status', params: function() { return {}; } },
    { name: 'runKbLint', method: 'run_kb_lint', params: function() { return {}; }, write: true },
    { name: 'getDuplicateReview', method: 'get_duplicate_review', params: function(filePath, relatedFile) { return { file_path: filePath, related_file: relatedFile }; } },
    { name: 'mergeDuplicateNotes', method: 'merge_duplicate_notes', params: function(filePath, relatedFile, title) { return { file_path: filePath, related_file: relatedFile, title: title || '' }; }, write: true },
    { name: 'mergeNoteGroup', method: 'merge_note_group', params: function(filePaths, title, deleteAuthorized) { return { file_paths: filePaths || [], title: title || '', delete_authorized: deleteAuthorized === true }; }, write: true },
    { name: 'scanMergeCandidates', method: 'scan_merge_candidates', params: function(preset, overrides) { return { preset: preset || 'balanced', overrides: overrides || {} }; }, write: true },
    { name: 'suggestTopicMergeNames', method: 'suggest_topic_merge_names', params: function(topics) { return { topics: topics || [] }; }, write: true },
    { name: 'previewTopicMerge', method: 'preview_topic_merge', params: function(topics, newTopic) { return { topics: topics || [], new_topic: newTopic || '' }; } },
    { name: 'mergeSimilarTopics', method: 'merge_similar_topics', params: function(topics, newTopic) { return { topics: topics || [], new_topic: newTopic || '' }; }, write: true },

    // ---- CLI Agent 桥接（claude/opencode/codex/gemini）----
    { name: 'listCliAgents', method: 'list_cli_agents', params: function() { return {}; } },
    { name: 'runCliAgent', method: 'run_cli_agent', params: function(agentId, prompt, workspacePath, options) { var opts = options || {}; return { agent_id: agentId, prompt: prompt, workspace_path: workspacePath || '', new_session: !!opts.newSession, model: opts.model || '', skip_permissions: opts.skipPermissions === undefined ? true : !!opts.skipPermissions }; }, write: true },
    { name: 'stopCliAgent', method: 'stop_cli_agent', params: function() { return {}; }, write: true },
    { name: 'clearCliAgentSession', method: 'clear_cli_agent_session', params: function(agentId, workspacePath) { return { agent_id: agentId || '', workspace_path: workspacePath || '' }; }, write: true },
    { name: 'generateVaultAgentsMd', method: 'generate_vault_agents_md', params: function() { return {}; }, write: true },

    // ---- 规则 ----
    { name: 'getProjectRules', method: 'get_project_rules', params: function() { return {}; } },
    { name: 'saveProjectRules', method: 'save_project_rules', params: function(rules) { return { rules: rules }; }, write: true },

    // ---- Workspace rules / Ingest ----
    { name: 'getWorkspaceRules', method: 'get_workspace_rules', params: function() { return {}; } },
    { name: 'saveWorkspaceRules', method: 'save_workspace_rules', params: function(opts) { return opts || {}; }, write: true },
    { name: 'needsWorkspaceRulesSetup', method: 'needs_workspace_rules_setup', params: function() { return {}; } },
    { name: 'startIngest', method: 'start_ingest', params: function(options) { var opts = options || {}; return { mode: opts.mode || 'full', file_paths: opts.file_paths || [], resume: !!opts.resume }; }, write: true },
    { name: 'cancelIngest', method: 'cancel_ingest', params: function() { return {}; }, write: true },
    { name: 'retryIngest', method: 'retry_ingest', params: function(options) { var opts = options || {}; return { mode: opts.mode || 'full', file_paths: opts.file_paths || [] }; }, write: true },
    { name: 'getIngestStatus', method: 'get_ingest_status', params: function() { return {}; } },
    { name: 'checkIngestUpdates', method: 'check_ingest_updates', params: function(options) { var opts = options || {}; return { file_paths: opts.file_paths || [] }; } },
    { name: 'ensureIngest', method: 'ensure_ingest', params: function(options) { var opts = options || {}; return { file_paths: opts.file_paths || [] }; }, write: true },
    { name: 'getJobs', method: 'get_jobs', params: function(options) { var opts = options || {}; return { include_finished: opts.include_finished !== false, limit: opts.limit || 50 }; } },

    // ---- 搜索 ----
    { name: 'searchFiles', method: 'search_files', params: function(query, topic, tag) { return { query: query, topic: topic || '', tag: tag || '' }; } },

    // ---- 文件操作 ----
    { name: 'deleteFile', method: 'delete_file', params: function(path) { return { path: path }; }, write: true },
    { name: 'revealInFinder', method: 'reveal_in_finder', params: function(path) { return { path: path }; } }
];

var generatedApi: Record<string, GeneratedApiFn> = {};
API_DEFS.forEach(function(def) {
    generatedApi[def.name] = createApiFunction(def);
});

var builtApi: Record<string, unknown> = {};
Object.assign(builtApi, generatedApi, {
    invoke: pyCall,

    // 特殊 API（涉及 Tauri 原生对话框 / 多步逻辑 / 分页预览）
    openWorkspace: openWorkspace,
    getThemePreference: getThemePreference,
    saveThemePreference: saveThemePreference,
    getWorkspaceStatus: getWorkspaceStatus,
    addFiles: addFiles,
    importFilesToWorkspace: importFilesToWorkspace,
    browseFolder: browseFolder,
    openArchiveDialog: openArchiveDialog,
    getFilePreview: getFilePreview,

    // 独立窗口
    openFileInNewWindow: openFileInNewWindow
});
window.api = builtApi as unknown as WindowApi;

window.getTauriEventAPI = getTauriEventAPI;

})();