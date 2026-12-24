/**
 * webui 前端全局类型声明。
 * 渐进迁移：仅 .ts 文件参与 tsc 检查；.js 保持原有运行时契约（window.* 互调）。
 * 声明按已迁移模块的实际消费面收缩，随迁移推进补全。
 */

export {};

declare global {
    interface UiConfig {
        [key: string]: any;
    }

    interface ApiConfig {
        [key: string]: any;
    }

    interface WindowApi {
        invoke(method: string, params?: Record<string, any>): Promise<any>;
        getApiConfig(): Promise<ApiConfig>;
        getUiConfig(): Promise<UiConfig>;
        getThemePreference(): Promise<string>;
        saveApiConfig(config: Partial<ApiConfig>): Promise<any>;
        saveUiConfig(config: Partial<UiConfig>): Promise<any>;
        getUserProfile(): Promise<any>;
        saveUserProfile(payload: { profile_md: string }): Promise<any>;
        saveThemePreference(theme: string): Promise<any>;

        // 工作区 / 主题 / 标签
        getWorkspaceTree(): Promise<any>;
        getTopicTree(): Promise<any>;
        topicMeta(topic: string): Promise<any>;
        createTopic(name: string, parent?: string): Promise<any>;
        createNoteFromDraft(title: string, topic?: string, content?: string, extra?: { archive_qa?: boolean; qa_citations?: RagCitation[] }): Promise<any>;
        getAllPending(): Promise<any>;
        retryCascadeTopic(topic: string): Promise<any>;
        retryAllCascadeFailures(): Promise<any>;
        dismissCascadeFailure(topic: string): Promise<any>;
        retryConvertFile(file: string): Promise<any>;
        dismissConvertFailure(file: string): Promise<any>;
        getDashboardStatus(): Promise<any>;
        resolveTopic(filePath: string, topic: string): Promise<any>;
        keepNoteInTopic(filePath: string, currentTopic: string, suggestedTopic: string): Promise<any>;
        applyTopicPlacementThreshold(): Promise<any>;
        mergeDuplicateTopics(): Promise<any>;
        deleteTopic(topicName: string): Promise<any>;
        moveFile(filePath: string, targetFolder: string): Promise<any>;

        // 书库 / 阅读器
        bookList(): Promise<any>;
        bookGet(bookId: string): Promise<any>;
        bookChapter(bookId: string, chapterId: string): Promise<any>;
        bookCreate(payload: any): Promise<any>;
        bookOutlineGenerate(bookId: string): Promise<any>;
        bookOutlineSave(bookId: string, toc: any[]): Promise<any>;
        bookGenerateAll(bookId: string): Promise<any>;
        bookGenerateChapter(bookId: string, chapterId: string): Promise<any>;
        bookCancelGeneration(bookId: string): Promise<any>;
        bookStatus(bookId: string): Promise<any>;
        bookReview(bookId: string): Promise<any>;
        bookPublish(bookId: string): Promise<any>;
        bookChat(payload: any): Promise<any>;
        bookExportMarkdown(bookId: string): Promise<any>;

        // 配置
        testApiConfig(cfg?: Partial<ApiConfig>): Promise<any>;
        getOnboardingStatus(): Promise<any>;
        markOnboardingDone(): Promise<any>;
        getComponentsStatus(): Promise<any>;
        installComponent(p: any): Promise<any>;
        uninstallComponent(p: any): Promise<any>;

        // 下载 / 转换 / 整合
        startWebDownload(urls: string[], aiAssist: boolean, includeImages: boolean): Promise<any>;
        autoConvertPending(): Promise<any>;
        refreshLog(): Promise<any>;
        onFileSelected(path: string): Promise<any>;
        saveFileContent(path: string, content: string, extra?: { frontmatter_patch?: Record<string, any> }): Promise<any>;
        readFileRaw(path: string): Promise<any>;
        importFilesDirect(files: string[]): Promise<any>;
        importTranscript(title: string, content: string, source: string): Promise<any>;
        listWatchedFolders(): Promise<any>;
        addWatchedFolder(path: string, recursive?: boolean): Promise<any>;
        removeWatchedFolder(path: string): Promise<any>;
        scanWatchedFolder(path: string, recursive?: boolean): Promise<any>;

        // 知识图谱 / 链接 / 语义
        getBacklinks(filePath: string): Promise<any>;
        getLinkStats(): Promise<any>;
        getGraphData(filter?: string): Promise<any>;
        getSemanticGraphData(options?: any): Promise<any>;
        getSemanticNeighbors(options?: any): Promise<any>;
        getSemanticPath(options?: any): Promise<any>;
        getSemanticRelationTypes(): Promise<any>;
        listSemanticPendingRelations(options?: any): Promise<any>;
        updateSemanticRelationStatus(relationId: string, status: string): Promise<any>;
        digestSemanticRelations(options?: { dry_run?: boolean; auto_confirm?: boolean }): Promise<any>;
        exportSemanticGraph(options: any): Promise<any>;
        confirmLink(fromPath: string, toPath: string): Promise<any>;
        rejectLink(fromPath: string, toPath: string): Promise<any>;
        getSemanticWorkbench(options?: any): Promise<any>;
        getSemanticDetail(kind: string, id: string): Promise<any>;
        getNoteSemanticContext(path: string): Promise<any>;
        getSemanticObjectWikiPage(kind: string, id: string): Promise<any>;
        publishSemanticObjectWikiPage(kind: string, id: string): Promise<any>;
        getSemanticCompileStatus(): Promise<any>;
        getSemanticChanges(options?: any): Promise<any>;
        getTopicBrief(options?: any): Promise<any>;
        generateWeeklyBrief(options?: any): Promise<any>;
        getIndexHealth(): Promise<any>;
        getStorageUsage(): Promise<any>;
        clearStorage(targets: string[]): Promise<any>;
        backupWorkspace(options?: any): Promise<any>;
        exportNotes(options?: any): Promise<any>;
        restoreWorkspaceBackup(options?: any): Promise<any>;
        startSemanticFullCompile(options?: any): Promise<any>;
        reviewSemanticEntityQuality(id: string, status?: string): Promise<any>;
        enqueueSemanticEntityQuality(id: string): Promise<any>;
        enqueueCrossKindSemanticMerges(): Promise<any>;
        resolveCrossKindMerges(dryRun?: boolean): Promise<any>;
        getSemanticEntityMergePreview(sourceId: string, targetId: string): Promise<any>;
        mergeSemanticEntities(sourceId: string, targetId: string): Promise<any>;
        getSemanticTopicWikiPage(topic: string): Promise<any>;
        publishSemanticTopicWikiPage(topic: string): Promise<any>;
        addSemanticEntityAlias(id: string, alias: string): Promise<any>;
        confirmAllLinks(): Promise<any>;

        // LLM 改写
        llmRewriteStream(filePath: string): Promise<any>;
        llmRewriteApply(filePath: string, rewrittenText: string): Promise<any>;

        // RAG
        ragChat(question: string, topics?: any, tags?: any, currentFile?: string, options?: any): Promise<any>;
        chatConversationList(options?: any): Promise<any>;
        chatConversationGet(id: string, options?: any): Promise<any>;
        chatConversationRename(id: string, title: string): Promise<any>;
        chatConversationDelete(id: string): Promise<any>;
        chatMessageAppend(message: any): Promise<any>;
        ragRebuildIndex(options?: any): Promise<any>;
        ragIndexStatus(): Promise<any>;
        runKbLint(options?: any): Promise<any>;
        getDuplicateReview(filePath: string, relatedFile?: string): Promise<any>;
        mergeDuplicateNotes(filePath: string, relatedFile: string, title?: string): Promise<any>;
        mergeNoteGroup(filePaths: string[], title?: string, deleteAuthorized?: boolean): Promise<any>;
        scanMergeCandidates(preset?: string, overrides?: any): Promise<any>;
        suggestTopicMergeNames(topics: string[]): Promise<any>;
        previewTopicMerge(topics: string[], newTopic?: string): Promise<any>;
        mergeSimilarTopics(topics: string[], newTopic?: string): Promise<any>;

        // CLI Agent 桥接
        listCliAgents(): Promise<any>;
        runCliAgent(agentId: string, prompt: string, workspacePath?: string, options?: any): Promise<any>;
        stopCliAgent(): Promise<any>;
        clearCliAgentSession(agentId?: string, workspacePath?: string): Promise<any>;
        generateVaultAgentsMd(): Promise<any>;

        // 规则 / Ingest / 任务
        getProjectRules(): Promise<any>;
        saveProjectRules(rules: any): Promise<any>;
        getWorkspaceRules(): Promise<any>;
        saveWorkspaceRules(opts?: any): Promise<any>;
        needsWorkspaceRulesSetup(): Promise<any>;
        startIngest(options?: any): Promise<any>;
        cancelIngest(): Promise<any>;
        retryIngest(options?: any): Promise<any>;
        getIngestStatus(): Promise<any>;
        checkIngestUpdates(options?: any): Promise<any>;
        ensureIngest(options?: any): Promise<any>;
        getJobs(options?: any): Promise<any>;

        // 搜索 / 文件操作
        searchFiles(query: string, topic?: string, tag?: string): Promise<any>;
        deleteFile(path: string): Promise<any>;
        revealInFinder(path: string): Promise<any>;

        // 特殊 API（对话框 / 多步逻辑 / 分页预览）
        openWorkspace(): Promise<any>;
        getWorkspaceStatus(): Promise<any>;
        addFiles(): Promise<string[]>;
        importFilesToWorkspace(): Promise<any>;
        browseFolder(): Promise<string>;
        openArchiveDialog(): Promise<any>;
        getFilePreview(path: string): Promise<any>;

        // 独立窗口
        openFileInNewWindow(path: string, name?: string): Promise<any>;
    }

    interface StorageKeys {
        GRAPH_LAYOUT: string;
        GRAPH_LAYOUT_MODE: string;
        GRAPH_SEMANTIC_LAYOUT: string;
        THEME: string;
        ACCENT_COLOR: string;
        DOWNLOADER_CONFIG: string;
        TREE_STATE: string;
        TREE_SHOW_FILE_COUNT: string;
        SIDEBAR_WIDTH: string;
        FONT_SIZE: string;
        SEMANTIC_WORKBENCH: string;
    }

    interface StorageModule {
        KEYS: StorageKeys;
        setItem(key: string, value: unknown, opts?: Record<string, any>): boolean;
        getItem(key: string, fallback?: unknown, opts?: Record<string, any>): unknown;
        setRaw(key: string, value: unknown, opts?: Record<string, any>): boolean;
        getRaw(key: string, fallback?: unknown, opts?: Record<string, any>): unknown;
        removeItem(key: string, opts?: Record<string, any>): boolean;
    }

    interface TypographyRow {
        family: string;
        style: string;
    }

    interface ThemeModule {
        toggleTheme(): void;
        setTheme(theme: string): void;
        applySystemTheme(): void;
        initSystemThemeListener(): void;
        applyTheme(theme: string): void;
        syncThemeRadioInputs(theme: string): void;
        applyAccentColor(accent: string): void;
        setAccentColor(accent: string): void;
        applyAccentBootstrap(): void;
        persistThemeLocal(theme: string): void;
        applyThemeBootstrap(): Promise<void>;
        setFontSize(size: string): void;
        restoreFontSize(): void;
        applyContentFonts(sidebarFont: string, previewFont: string): void;
        applyTypography(settings: Record<string, any>): Record<string, TypographyRow>;
        restoreTypography(): Record<string, TypographyRow>;
        normalizeTypography(input: any): Record<string, TypographyRow>;
        restoreSidebarWidth(): void;
        initResizer(): void;
        initPreviewResizer(): void;
    }

    interface I18nModule {
        t(key: string, params?: Record<string, string | number>): string;
        loadLocale(locale: string): Promise<void>;
        setLocale(locale: string): Promise<void>;
        applyDomI18n(root?: ParentNode): void;
        initI18n(): Promise<any>;
        whenReady(fn: () => void): void;
        getLocale(): string;
        isReady(): boolean;
    }

    interface PersistedState {
        apiConfig: ApiConfig | null;
        uiConfig: UiConfig | null;
        themePreference: string | null;
        workspacePath: string | null;
    }

    interface StateModule {
        get(): PersistedState;
        loadAllConfig(): Promise<PersistedState>;
        loadApiConfig(): Promise<ApiConfig | null>;
        loadUiConfig(force?: boolean): Promise<UiConfig | null>;
        loadThemePreference(force?: boolean): Promise<string | null>;
        saveApiConfig(config: Partial<ApiConfig>): Promise<any>;
        saveUiConfig(config: Partial<UiConfig>): Promise<any>;
        saveThemePreference(theme: string): Promise<void>;
        setWorkspacePath(path: string): void;
        getUi(key?: string): any;
        setUi(key: string, value: any): void;
    }

    /** 会话内 UI 运行时状态（与 state.ts 的 _ui 初始形状一致）。
     * 允许任意增删键（见 state.ts 注释），索引签名保留该契约；
     * 已知键走精确类型，拼写/类型错误会被 tsc 捕获。 */
    interface AppUiState {
        selectedFilePath: string | null;
        selectedFileName: string | null;
        activeTreeItem: Element | null;
        treeExpandedState: Record<string, boolean>;
        currentSidebarView: string;
        linkFilter: string;
        graphFilter: string;
        graphMode: string;
        lastFileTreeData: any;
        lastTopicData: any;
        [key: string]: any;
    }

    /** RAG 问答的引用条目（sidecar/rag/chat_answer.py 产出）。
     * 原文证据是数字编号；对象证据为 "O1"、关系证据为 "R1"，只有数字编号才可点开原文。 */
    interface RagCitation {
        index: number | string;
        file_path?: string;
        file_name?: string;
        source_label?: string;
        section_title?: string;
        topic?: string;
        source_type?: 'vector' | 'web' | 'object' | 'relation' | string;
        score?: number | null;
        url?: string;
        object_id?: string;
        object_kind?: 'entity' | 'concept' | string;
        relation_id?: string;
        relation_type?: string;
        start_line?: number | null;
        end_line?: number | null;
    }

    /** 引用质量评级（sidecar/rag/chat_support.py:_citation_quality） */
    interface RagCitationQuality {
        level?: 'none' | 'weak' | 'focused' | 'balanced' | 'broad' | 'web' | string;
        source_count?: number;
        top_score?: number | null;
    }

    /** 检索过程调试信息（HYDE / 候选收敛 / 降级通道等） */
    interface RagRetrievalDebug {
        cached?: boolean;
        legacy_cache?: boolean;
        hyde_enabled?: boolean;
        hyde_query?: string | null;
        raw_hits?: number | null;
        mmr_kept?: number | null;
        final?: number | null;
        anchor_terms?: string[];
        degraded?: string[];
        [key: string]: unknown;
    }

    /** 检索面板的 Top 片段 */
    interface RagRetrievalSource {
        path?: string;
        section_title?: string;
        score?: number | null;
        rerank_score?: number | null;
    }

    /** rag_retrieval 事件的 data（sidecar/rag/chat_support.py:_build_retrieval_meta） */
    interface RagRetrievalData {
        intent?: string;
        hyde_enabled?: boolean;
        hyde_query?: string | null;
        retrieval_debug?: RagRetrievalDebug;
        top_sources?: RagRetrievalSource[];
        degraded?: string[];
        semantic?: Record<string, unknown>;
    }

    /** rag_index_built / rag-index-progress 的 data（与检索元信息复用同一 data 通道） */
    interface RagIndexEventPayload {
        success?: boolean;
        chunk_count?: number;
        percent?: number;
        message?: string;
    }

    /** python-event 里 RAG 相关事件（TypeScript 侧按 type 分支读取字段） */
    interface RagChatEvent {
        type: string;
        subtype?: string;
        session_id?: string;
        token?: string;
        answer?: string;
        suggestions?: string[];
        citations?: RagCitation[];
        citation_quality?: RagCitationQuality;
        message?: string;
        cooldown?: boolean;
        data?: RagRetrievalData & RagIndexEventPayload;
        success?: boolean;
        chunk_count?: number;
    }

    /** ragChat 的调用选项（selection_* 由划词解释传入） */
    interface RagChatRequestOptions {
        history?: Array<{ role: string; content: string }>;
        sessionId?: string;
        selectionLookup?: boolean;
        selectionRoute?: string;
        selectionContext?: string;
        forceRetry?: boolean;
    }

    interface ChatConversationMessage {
        id?: string;
        seq?: number;
        role: string;
        content: string;
        created_at?: number;
        citations?: RagCitation[];
        citation_quality?: RagCitationQuality;
        suggestions?: string[];
        compressed?: boolean;
    }

    interface ChatConversationSummary {
        id: string;
        title: string;
        created_at: number;
        updated_at: number;
        message_count: number;
        preview?: string;
        title_source?: string;
    }

    /** books/{book_id}/book.json 的目录条目 */
    interface BookTocEntry {
        id: string;
        title?: string;
        order?: number | string;
        path?: string | null;
        status?: string;
    }

    /** 书库列表项 / 当前书籍（book.json 摘要） */
    interface BookSummary {
        id: string;
        title?: string;
        subtitle?: string;
        status?: string;
        chapter_count?: number;
        word_count?: number;
        toc?: BookTocEntry[];
    }

    /** book_chapter RPC 返回的章节实体 */
    interface BookChapterBody {
        id: string;
        title?: string;
        content?: string;
    }

    /** books.ts 的当前章节游标（正文 id + 相邻章节 id） */
    interface BookChapterCursor {
        id: string;
        prev_id: string | null;
        next_id: string | null;
    }

    interface BookChapterResult {
        success?: boolean;
        message?: string;
        chapter?: BookChapterBody | null;
        prev_id?: string | null;
        next_id?: string | null;
    }

    interface BookReviewItem {
        level?: 'error' | 'warning' | string;
        message?: string;
        chapter_id?: string;
    }

    interface BookReviewSummary {
        chapter_count?: number;
        written?: number;
        word_count?: number;
        citation_resolved?: number;
        citation_total?: number;
        errors?: number;
        warnings?: number;
        publishable?: boolean;
    }

    interface BookReviewReport {
        success?: boolean;
        message?: string;
        summary?: BookReviewSummary;
        items?: BookReviewItem[];
    }

    interface BookGenerationState {
        progress?: number;
        stage?: string;
        current_chapter?: string;
    }

    interface BookStatusResult {
        success?: boolean;
        message?: string;
        running?: boolean;
        state?: BookGenerationState;
    }

    interface BookListResult {
        success?: boolean;
        message?: string;
        books?: BookSummary[];
    }

    interface BookDetailResult {
        success?: boolean;
        message?: string;
        book: BookSummary;
    }

    interface BookActionResult {
        success?: boolean;
        message?: string;
        running?: boolean;
        index_rebuild_started?: boolean;
    }

    interface BookExportResult {
        success?: boolean;
        message?: string;
        file_path?: string;
        absolute_path?: string;
    }

    /** book_chat_* 事件 detail（books.ts 监听，event-listeners 转发） */
    interface BookChatEventDetail {
        type: string;
        token?: string;
        answer?: string;
        citations?: RagCitation[];
        message?: string;
    }

    interface BookChatEvent {
        detail?: BookChatEventDetail;
    }

    interface BookChatMessage {
        role: 'user' | 'assistant';
        content: string;
    }

    /** books.ts 的引用跳转载荷：书内章节或笔记原文 */
    interface BookCitation {
        heading?: string;
        section_title?: string;
        source_type?: string;
        chapter_id?: string;
        file_path?: string;
        file_name?: string;
    }

    interface BookmarkItem {
        chapter_id: string;
        title?: string;
        created_at?: number;
    }

    interface ReadingProgressItem {
        chapter_id: string;
        updated_at: number;
    }

    /** 工作区文件树节点（getWorkspaceTree / getTopicTree 返回） */
    interface WorkspaceTreeNode {
        name: string;
        path: string;
        type?: 'file' | 'folder' | string;
        modified?: string | number;
        file_count?: number;
        children?: WorkspaceTreeNode[];
    }

    /** 后台任务条目（job_center / get_jobs 返回） */
    interface JobInfo {
        id?: string;
        kind?: string;
        status?: string;
        progress?: number;
        message?: string;
    }

    interface PendingItem {
        kind?: string;
        type?: string;
        label?: string;
        path?: string;
    }

    /** getAllPending 的原始载荷 */
    interface PendingPayload {
        items?: PendingItem[];
        cascade_failures?: unknown[];
        convert_failures?: unknown[];
        lint?: { summary?: { total?: number } };
    }

    /** home.ts 归一后的待处理计数 */
    interface PendingSummary {
        count: number;
        topics: number;
        cascade: number;
        convert: number;
        lint: number;
    }

    /** pending.ts 收件箱条目（get_all_pending 汇总，字段按 type/action 出现） */
    interface PendingViewItem {
        type?: string;
        action?: string;
        title?: string;
        file?: string;
        file_path?: string;
        topic?: string;
        topics?: string[];
        current_topic?: string;
        files?: string[];
        related_file?: string;
        suggestion?: string;
        suggested_title?: string;
        suggested_name?: string;
        primary_file?: string;
        score?: number;
        coverage?: number;
        content_score?: number;
        title_score?: number;
        topic_score?: number;
        matches?: Array<{ left?: string; similarity?: number }>;
        message?: string;
        error?: string;
        count?: number;
        reason?: string;
    }

    interface PendingViewPayload {
        success?: boolean;
        items?: PendingViewItem[];
        count?: number;
        summary?: Record<string, number>;
        topic_options?: string[];
    }

    /** pending.ts 从 DOM data-* 还原出的条目上下文 */
    interface PendingItemInfo {
        el: Element;
        idx: number;
        filePath: string;
        relatedFile: string;
        topic: string;
        currentTopic: string;
        files: string[];
        topics: string[];
        suggestedTitle: string;
        suggestedName: string;
        actionKind: string;
    }

    interface DuplicateReviewNote {
        title?: string;
        body?: string;
    }

    interface DuplicateReviewResult {
        success?: boolean;
        message?: string;
        exact?: boolean;
        primary?: DuplicateReviewNote;
        related?: DuplicateReviewNote;
    }

    interface TopicMergeSuggestion {
        name?: string;
        reason?: string;
    }

    interface SuggestTopicMergeNamesResult {
        success?: boolean;
        message?: string;
        names?: TopicMergeSuggestion[];
    }

    interface TopicMergePreview {
        success?: boolean;
        message?: string;
        note_count?: number;
        conflicts?: Array<{ name?: string }>;
        surveys?: string[];
    }

    interface IngestStatus {
        running?: boolean;
        needs_resume?: boolean;
        success?: boolean;
        message?: string;
    }

    interface RagIndexStatus {
        success?: boolean;
        enabled?: boolean;
        built?: boolean;
        needs_rebuild?: boolean;
        chunk_count?: number;
        message?: string;
    }

    interface UpdatePlan {
        success?: boolean;
        message?: string;
        action?: string;
        mode?: string;
        file_paths?: string[];
        resume?: boolean;
    }

    interface DashboardStats {
        notes?: number;
        topics?: number;
    }

    /** get_dashboard_status RPC 返回 */
    interface DashboardStatus {
        success?: boolean;
        pending?: PendingPayload;
        pending_summary?: PendingSummary;
        jobs?: JobInfo[];
        ingest?: IngestStatus;
        stats?: DashboardStats;
        update_plan?: UpdatePlan | null;
        index?: RagIndexStatus | null;
    }

    /** home.ts 顶部推荐条的命令描述 */
    interface HomeCommand {
        titleKey: string;
        descKey: string;
        params: Record<string, string | number>;
        action: string;
        actionTextKey: string;
    }

    /** get_semantic_changes 的条目 */
    interface SemanticChangeItem {
        label?: string;
        object_id?: string;
        object_kind?: string;
        source_path?: string;
        change_kind?: string;
    }

    interface SemanticChangeCount {
        change_kind?: string;
        count?: number;
    }

    interface SemanticChangesResult {
        success?: boolean;
        message?: string;
        days?: number;
        counts?: SemanticChangeCount[];
        items?: SemanticChangeItem[];
        total?: number;
    }

    /** get_semantic_detail 的原文出处（semantic/detail.py） */
    interface SemanticDetailSource {
        path?: string;
        title?: string;
        heading_path?: string[];
        start_line?: number;
        excerpt?: string;
        topic?: string;
    }

    /** get_semantic_detail 的相关对象 */
    interface SemanticDetailRelated {
        object_kind?: string;
        object_id?: string;
        object_name?: string;
        relation_type?: string;
    }

    interface SemanticAuditEntry {
        action?: string;
        created_at?: string | number;
    }

    /** get_semantic_workbench 的列表项：objects / quality / links 三类 tab 共用，字段按 tab 出现。
     *  id 在 objects、quality tab 必有；links tab 条目以 from/to 标识。 */
    interface SemanticWorkbenchItem {
        id?: string;
        canonical_name?: string;
        description?: string | null;
        entity_type?: string | null;
        mention_count?: number;
        confidence?: number | null;
        // quality tab（semantic/quality.py）
        entity_id?: string;
        entity_name?: string;
        rule?: string;
        status?: string;
        reason?: string;
        candidate_names?: string[];
        candidate_ids?: string[];
        // links tab（workspace/.links.json）
        from?: string;
        to?: string;
        has_reverse?: boolean;
    }

    /** 工作台详情面板的对象详情（entity / concept） */
    interface SemanticObjectDetail extends SemanticWorkbenchItem {
        sources?: SemanticDetailSource[];
        aliases?: string[];
        audit?: SemanticAuditEntry[];
        related?: SemanticDetailRelated[];
    }

    /** get_semantic_workbench({tab:'overview'}) 的概览指标 */
    interface SemanticWorkbenchOverview {
        documents?: number;
        blocks?: number;
        concepts?: number;
        entities?: number;
        updated_at?: string | number | null;
        source_documents?: number;
        complete_documents?: number;
        partial_documents?: number;
        pending_documents?: number;
        uncompiled_documents?: number;
        topics?: number;
        topics_with_changes?: number | string[];
    }

    interface SemanticPromptVersionStatus {
        prompt_version?: string | null;
        prompt_version_latest?: string;
        prompt_version_stale?: boolean;
    }

    /** 语义编译任务状态（job_center 的 job 条目） */
    interface SemanticCompileJob {
        status?: string;
        message?: string;
        progress?: number;
    }

    /** get_semantic_workbench 的查询参数 */
    interface SemanticWorkbenchQuery {
        tab?: string;
        query?: string;
        status?: string;
        intensity?: string;
        limit?: number;
        offset?: number;
    }

    /** 周报 / 主题简报生成结果 */
    interface WeeklyBriefResult {
        success?: boolean;
        message?: string;
        brief?: string;
        fallback?: boolean;
        topics?: Array<string | { name?: string }>;
    }

    /** create_note_from_draft 返回 */
    interface NoteCreateResult {
        success?: boolean;
        message?: string;
        path?: string;
    }

    /** 外部 CLI Agent 的工具调用参数（模型输出的任意 JSON，已知字段做精确声明） */
    interface CliToolInput {
        file_path?: string;
        path?: string;
        from_path?: string;
        to_path?: string;
        topic?: string;
        query?: string;
        pattern?: string;
        glob_pattern?: string;
        command?: string;
        cmd?: string;
        description?: string;
        prompt?: string;
        q?: string;
        skill?: string;
        name?: string;
        url?: string;
        [key: string]: unknown;
    }

    /** CLI 工具调用结果（string 或含 content/text/message 的对象） */
    interface CliToolResultObject {
        content?: Array<{ text?: string }>;
        text?: string;
        message?: string;
    }

    /** list_cli_agents 返回的单个 agent */
    interface CliAgentInfo {
        id: string;
        name: string;
        installed?: boolean;
        resolved_path?: string;
    }

    /** cli_agent_tool 事件载荷（cli-agent.ts 渲染工具卡片） */
    interface CliToolEventPayload {
        phase?: string;
        tool_id?: string;
        tool?: string;
        input?: CliToolInput;
        input_ready?: boolean;
        success?: boolean;
        result?: unknown;
    }

    /** cli_agent_* 事件载荷（sidecar cli_agent_runner 推送） */
    interface CliAgentEvent extends CliToolEventPayload {
        type?: string;
        continue_session?: boolean;
        content?: string;
        seconds?: number;
        kind?: string;
        stopped_by_user?: boolean;
        message?: string;
        sandbox_enforced?: boolean;
        sandbox_mode?: string;
        sandbox_reason?: string;
    }

    interface Window {
        api: WindowApi;
        __TAURI__: any;
        __TAURI_INTERNALS__: any;
        getTauriEventAPI: () => any;
        Storage: StorageModule;
        state: StateModule;
        uiConfig: UiConfig | null;
        AppState: AppUiState;
        t: (key: string, params?: Record<string, string | number>) => string;
        I18nModule: I18nModule;
        ThemeModule: ThemeModule;
        setTheme(theme: string): void;
        setAccentColor(accent: string): void;
        setFontSize(size: string): void;
        escapeHtml(text: unknown): string;
        escapeAttr(str: unknown): string;
        safeUrl(url: string): string;
        formatFileSize(bytes: number | null | undefined): string;
        formatModifiedTime(timestamp: number | null | undefined): string;
        Path_stem(p: string): string;
        b64ToUint8(b64: string): Uint8Array;
        b64DecodeUtf8(b64: string): string;
        loadLazyScript(src: string): Promise<boolean>;
        ensureLib(name: string, src: string, css?: string): Promise<boolean>;
        ensureMarkedConfigured(): Promise<boolean>;
        toggleSidebar(): void;
        toggleFileListSidebar(): void;
        toggleNoteList(): void;
        openWorkspace(): void;
        showSettings(): void;
        importFiles(): void;
        switchTab(index: number): void;
        closePreviewPanel(): void;
        togglePendingView(): void;
        toggleEditMode(): void;
        toggleGraphPanel(): void;
        switchViewMode(mode: string): void;
        ViewMode: {
            currentMode(): 'notes' | 'graph' | 'chat';
            sync(): 'notes' | 'graph' | 'chat';
            switchMode(mode: string): void;
            closeGraphIfOpen(): void;
        } | undefined;
        toggleBooksPanel(): void;
        BooksModule: {
            init(): void;
            toggle(): void;
            show(): void;
            hide(): void;
            close(): void;
            loadBooks(force?: boolean): Promise<any>;
            openBook(bookId: string): Promise<any>;
            openChapter(chapterId: string): Promise<any>;
            prevChapter(): Promise<any>;
            nextChapter(): Promise<any>;
            generateOutline(): Promise<any>;
            generateAll(): Promise<any>;
            regenerateChapter(chapterId: string): Promise<any>;
            regenerateCurrentChapter(): Promise<any>;
            openOutlineEditor(): void;
            closeOutlineEditor(): void;
            addOutlineChapter(): void;
            saveOutlineEditor(): Promise<any>;
            regenerateOutlineFromEditor(): Promise<any>;
            cancelGeneration(): Promise<any>;
            createBookPrompt(): void;
            createFromTopic(topic: string): Promise<any>;
            cancelCreate(): void;
            submitCreate(auto?: boolean): Promise<any>;
            refreshStatus(fromPoll?: boolean): Promise<any>;
            openReview(): Promise<any>;
            closeReview(): void;
            publishBook(): Promise<any>;
            toggleChat(): void;
            closeChat(): void;
            sendChat(): Promise<any>;
            askSelection(text: string): void;
            toggleBookmark(chapterId?: string): void;
            exportMarkdown(): Promise<any>;
            openCitation(citation: BookCitation): void;
            reset(): void;
        } | undefined;
        toggleSearchModal(): void;
        toggleAIPanel(): void;
        toggleAIFocus?(): void;
        AssistantModule: {
            init(): void;
            handleEvent(evt: RagChatEvent): void;
            rebuildIndex(): void;
            toggle(): void;
            toggleFocus(): void;
            close(): void;
            ensureOpen(): void;
            ensurePageOpen(): void;
            closePage(): void;
            ask(question: string): void;
            askSelection(selection: string, options?: { route?: string; context?: string }): void;
            isStreaming(): boolean;
            resetConversation(): void;
            renderHistoryMessages(messages: ChatConversationMessage[], options?: { prepend?: boolean }): void;
            showSystemNotice(text: string): void;
            focusInput(): void;
        } | undefined;
        ChatHistoryModule: {
            init(): void;
            refreshList(): Promise<void>;
            onUserMessage(content: string): string;
            onAssistantMessage(content: string, extras?: { citations?: RagCitation[]; citation_quality?: RagCitationQuality; suggestions?: string[] }): void;
            ensureConversationId(): string;
            getCurrentConversationId(): string | null;
            startNewConversation(): void;
            loadOlderMessages(): Promise<void>;
            isListOpen(): boolean;
        } | undefined;
        closeSettingsPanel(): void;
        saveApiConfig(config?: Partial<ApiConfig>): void;
        testApiConfigConnection(): void;
        clearApiKey(): void;
        EditorModule: {
            renderMarkdownPreview?(content: string): string;
            isActive?: boolean;
            exitEditMode?(): void;
            initMarked?(): void;
            getEffectiveTheme?(): string;
            updateHljsTheme?(): void;
            toggleEditMode?(): Promise<void>;
        } | undefined;
        Graph3Tier: { pauseResize?(): void; resumeResize?(): void; load?(data?: any, silent?: boolean): void; stopSimulation?(): void; zoomIn?(): void; zoomOut?(): void; zoomReset?(): void } | undefined;
        HomeDashboardModule: {
            refresh?(): void;
            init?(): void;
            show?(): void;
            checkUpdates?(): Promise<any>;
            runRecommendedAction?(): void;
            deriveRecommendation?(summary: PendingSummary | null, ingestStatus: IngestStatus | null, jobs: JobInfo[] | null, updatePlan: UpdatePlan | null, indexStatus: RagIndexStatus | null): HomeCommand;
            countFiles?(nodes: WorkspaceTreeNode[] | null | undefined): number;
            countTopics?(nodes: WorkspaceTreeNode[] | null | undefined): number;
            openSemanticChanges?(): void;
            generateWeeklyBrief?(): void;
            saveWeeklyBriefAsNote?(): void;
            showWeeklyBriefModal?(): void;
            close?(): void;
        } | undefined;
        InspectorModule: {
            onFileSelected?(path: string | null): void;
            switchTab(tabName: string): void;
            loadProperties?(filePath: string | null): void;
            loadBacklinks?(filePath: string | null): void;
            loadSemantic?(filePath: string | null): void;
            setChatMode(mode: string): void;
            init?(): void;
            getCurrentTab?(): string;
        } | undefined;        NoteListModule: {
            showTopicNotes?(path: string, name?: string): void;
            showAllNotes?(): void;
            setActiveFile?(path: string): void;
            refresh?(): void;
            getCurrentTopic?(): any;
            clearSelection?(): void;
            init?(): void;
            toggleNoteList?(): void;
            getCurrentTopicInfo?(): any;
        } | undefined;
        SemanticGraphModule: {
            load?(data?: any): void;
            setModeActive?(active: boolean): void;
            refresh?(): void;
            zoomIn?(): void;
            zoomOut?(): void;
            zoomReset?(): void;
            togglePathMode?(): void;
            toggleRelationFilter?(force?: boolean): void;
            togglePendingPanel?(force?: boolean): void;
            locateObject?(kind: string, objectId: string): void;
            clearCenter?(): void;
            cycleLayout?(): void;
            exportSvg?(): void;
            exportPng?(): void;
            isActive?(): boolean;
        } | undefined;
        StatusbarModule: {
            setRewriting?(active: boolean, message?: string): void;
            onFileSelected?(path: string): void;
            setMetadataToggleVisible?(visible: boolean): void;
            updateCursor?(line: number, col: number): void;
            updateFromContent?(path: any, content: any, fileName?: string): void;
            updateSaveStatus?(status: string, message?: string): void;
            updateMessage?(message: string, options?: any): void;
            setSaveButtonVisible?(visible: boolean): void;
            setDiscardButtonVisible?(visible: boolean): void;
            setDraftActionsVisible?(visible: boolean): void;
            clearStats?(): void;
        } | undefined;
        NoteDraftModule: {
            clearActiveDraft?(): void;
            refreshDraftChrome?(content?: string): void;
            setActiveDraft?(id?: any): void;
            updateDraft?(id?: any, patch?: any): any;
            createNoteInContext?(template?: any): Promise<any>;
            pathToTopic?(folderPath: string): string;
            extractTitleFromMarkdown?(content: string): string;
            createDraft?(topic: string, folderPath: string, template?: string): any;
            getDraft?(id: any): any;
            removeDraft?(id: any): void;
            isDraftActive?(): boolean;
            openDraft?(draft: any): Promise<boolean>;
            commitCurrentDraft?(): Promise<any>;
            discardCurrentDraft?(): Promise<any>;
            bindShortcuts?(): void;
        } | undefined;
        OnboardingModule: {
            maybeStart(): Promise<void>;
            open(): void;
            skip(): void;
        } | undefined;
        WorkspaceModule: {
            checkWorkspaceStatus(): Promise<any>;
            openWorkspace?(): Promise<any>;
            updateWorkspaceDisplay?(workspacePath: any): void;
            showWorkspaceOptions?(): void;
            addFiles?(): Promise<any>;
            addFolder?(): Promise<any>;
            clearFiles?(): void;
            showSettings?(): void;
        } | undefined;
        _rewritingFilePath: string | null;
        _pendingSectionLocate: string;
        loadPendingItems(): void;
        __componentInstallBound?: boolean;
        __ragIndexProgressBound?: boolean;
        SettingsComponents: {
            initRagSettings(): void;
            initIngestAutoSettings(): void;
            initAssistantSettings(): void;
            initAutoTopicSettings(): void;
            initTopicAutoThresholdSettings(): void;
            initMergePresetSettings(): void;
            initMergeAdvancedSettings(): void;
            applyMergeAdvancedToForm(overrides: any): void;
            initCliSettings(): void;
            applyRagSettingsToForm(uiConfig: any): void;
            applyAssistantSettingsToForm(uiConfig: any): void;
            applyCliSettingsToForm(uiConfig: any): void;
            refreshCliAgentsSettings(): Promise<any>;
            persistCliAgentId(agentId: string): void;
            syncCliAgentSelectors(agentId: any): void;
            saveAssistantUiConfig(partial: any): Promise<any>;
            refreshStorageUsage(): Promise<any>;
        } | undefined;
        DownloaderModule: {
            openDownloadModal(): void;
            closeDownloadModal(): void;
            autoSaveModalConfig(): void;
            startDownloadFromModal(): Promise<any>;
            loadWatchedFolders(): Promise<any>;
            getDownloadState(): any;
        } | undefined;
        closeDownloadModal(): void;
        openDownloadModal(): void;
        startDownloadFromModal(): Promise<any>;
        App: {
            init(): Promise<void>;
            initMarked?(): void;
            ensureMarkedConfigured?(): Promise<boolean>;
            initSystemThemeListener?(): void;
            applyTheme?(theme: string): void;
            setTheme?(theme: string): void;
            initResizer?(): void;
            initPreviewResizer?(): void;
            checkWorkspaceStatus?(): Promise<void>;
            initWorkspaceFileWatcher?(): void;
        } | undefined;
        EventListeners: {
            init?(): void;
            initWorkspaceFileWatcher?(): void;
            initSidecarErrorListener?(): void;
            initRagEventListener?(): void;
            refreshWorkspaceViewsAfterChange?(): void;
            refreshCurrentSidebarView?(force?: any): void;
            refreshKnowledgeGraph?(): void;
            markInitialIngestDone?(): void;
        } | undefined;
        GraphLayoutParams: {
            open?(category?: string): void;
            close?(): void;
            apply?(): void;
            reset?(): void;
            defaults?: Record<string, number>;
            schema?: any[];
            load?(): any;
            save?(cfg: any): void;
            resetStorage?(): void;
            loadMode?(): string;
            saveMode?(mode: string): void;
            buildForm?(cfg: any): void;
            readForm?(): any;
            scheduleApply?(): void;
        } | undefined;
        IngestModule: {
            startIngest?(mode?: any, filePaths?: any, options?: any): Promise<any>;
            cancelIngest?(): Promise<any>;
            retryIngest?(mode?: any): Promise<any>;
            handleEvent?(data: any): void;
            initIngestUi?(): void;
            refresh?(): void;
        } | undefined;
        JobCenterModule: { refresh?(options?: any): Promise<any>; getJobs?(options?: any): any[]; getJob?(id: any): any; handleJobUpdate?(job: any): void; replaceJobs?(jobs: any): any[]; show?(): void } | undefined;
        OrganizeRulesModule: { show?(): void; save?(): void; close?(): void; load?(): void; init?(): void; open?(): Promise<boolean>; maybePromptSetup?(flag?: any): Promise<boolean> } | undefined;
        QuickCreateModule: { open?(options?: any): void; close?(): void; init?(): void } | undefined;
        RewriteManager: {
            run?(options?: any): Promise<any>;
            stop?(): void;
            flush?(): void;
            updateStatus?(status: string): void;
            onLLMRewrite?(): Promise<any>;
            onRewriteConfirm?(): Promise<any>;
            onRewriteCancel?(): void;
            setEditorRewriting?(filePath: any, isRewriting: any): void;
        } | undefined;
        SelectionToolsModule: { init?(): void; destroy?(): void; hide?(): void; askKnowledge?(text: any, route?: any): void; searchNotes?(text: any): void; webSearch?(text: any): void } | undefined;
        SettingsGeneral: {
            init?(): void;
            initReliabilitySettings?(): void;
            closeSettingsPanel?(): void;
            saveApiConfig?(config?: Partial<ApiConfig>): void;
            loadApiConfigToForm?(): void;
            refreshLog?(): void;
            resetApiConfig?(): Promise<any>;
            saveFontSize?(size: string): void;
            saveFontFamily?(family: string): void;
            saveTypographySettings?(): void;
            applyTypographyToForm?(): void;
            loadUiConfigToForm?(): void;
            setLocale?(locale: string): void;
        } | undefined;
        SettingsSemantic: { init?(): void; applySemanticSettingsToForm?(uiConfig: any): void; initSemanticWorkbenchSettings?(): void; saveSemanticWorkbenchConfig?(): Promise<any>; readSemanticWorkbenchPrefs?(): any; persistSemanticWorkbenchPrefs?(config: any): void } | undefined;
        TabsModule: { open?(tabId: string): void; switchTab?(id: string): void } | undefined;
        cachedReadFileRaw(path: string): Promise<any>;
        closeProjectRulesModal(): void;
        closeSearchModal(): void;
        createNoteFromNoteList(): void;
        graphApplyLayoutSettings(): void;
        graphCloseLayoutSettings(): void;
        graphOpenLayoutSettings(): void;
        graphResetLayoutSettings(): void;
        onSearchResultClick(el?: any): void;
        openQuickCreate(tab?: string): void;
        openSearchModal(query?: string): void;
        refreshLog(): void;
        refreshWorkspaceViewsAfterChange(): void;
        resetApiConfig(): Promise<any>;
        runPostWorkspaceSetup(): void;
        saveProjectRulesModal(): void;
        saveFontFamily(key: string, value: string): Promise<void>;
        saveTypographySettings(): void;
        setLocale(locale: string): void;
        showProjectRulesModal(): void;
        toast: any;
        _pendingViewVisible: boolean;
        _rewriteBuffer: string;
        _rewriteDisplayText: string;
        _rewriteDoneData: any;
        _rewriteFinished: boolean;
        _rewriteFlushTimer: any;
        _rewriteLLMDone: boolean;
        _rewriteOriginalText: string;
        _rewritePendingFilePath: string | null;
        _rewritePendingText: string | null;
        _rewriteStreamText: string;
        _rewriteStreamUnlisten: (() => void) | null;
        SettingsModule: {
            saveFontSize?(size: string): void;
            persistCliAgentId?(id: string): void;
            switchSettingsTab?(tabName: string): void;
            saveApiConfig?(config?: Partial<ApiConfig>): void;
            loadApiConfigToForm?(): void;
            refreshLog?(): void;
            closeSettingsPanel?(): void;
            resetApiConfig?(): Promise<any>;
            saveFontFamily?(family: string): void;
            saveTypographySettings?(): void;
            applyTypographyToForm?(): void;
            loadUiConfigToForm?(): void;
            setLocale?(locale: string): void;
            initRagSettings?(): void;
            initIngestAutoSettings?(): void;
            initAutoTopicSettings?(): void;
            initTopicAutoThresholdSettings?(): void;
            initMergePresetSettings?(): void;
            initMergeAdvancedSettings?(): void;
            applyMergeAdvancedToForm?(overrides: any): void;
            initCliSettings?(): void;
            applyRagSettingsToForm?(uiConfig: any): void;
            applyCliSettingsToForm?(uiConfig: any): void;
            refreshCliAgentsSettings?(): Promise<any>;
            syncCliAgentSelectors?(agentId: any): void;
            applySemanticSettingsToForm?(uiConfig: any): void;
            initSemanticWorkbenchSettings?(): void;
            saveSemanticWorkbenchConfig?(): Promise<any>;
            initAssistantSettings?(): void;
            applyAssistantSettingsToForm?(uiConfig: any): void;
        } | undefined;
        SettingsAI: {
            init(): void;
            applyToForm(cfg: any): void;
        } | undefined;
        AIGate: {
            apply(cfg: any): void;
            refresh(): Promise<any>;
            isOn(feature: 'chat' | 'writing' | 'compile' | 'semantic'): boolean;
            guard(feature: 'chat' | 'writing' | 'compile' | 'semantic'): boolean;
        } | undefined;
        Icons: { get(name: string, size?: number): string; all?(): Record<string, string> } | undefined;
        _deactivatePendingBtn?: (() => void) | undefined;
        updateHomeStats?: (() => void) | undefined;
        switchSidebarView(view: string): void;
        closePreview(): void;
        backToContent(): void;
        showPreview(options: { path: string; name?: string }): void;
        TiptapEditorModule: {
            hideEditorUI?(): Promise<any> | void;
            openMarkdownInEditor?(content: string, path: string, draftMeta?: any): Promise<boolean>;
            preloadModules?(): Promise<any>;
            flushSave?(): Promise<any>;
        } | undefined;
        TiptapModules: any;
        TiptapEditor: {
            whenModulesReady?(timeoutMs?: number): Promise<boolean>;
            isActive?: boolean;
            filePath?: string | null;
            originalContent?: string;
            userEdited?: boolean;
            instance?: {
                commands: { setContent(html: string, emitUpdate?: boolean): void };
                setEditable(editable: boolean): void;
            };
        } | undefined;
        SemanticWorkbenchModule: {
            init(): void;
            show(category?: string): void;
            hide(): void;
            deactivate(): void;
            load(): void;
            openObject(kind: 'entity' | 'concept', id: string): void;
            isVisible(): boolean;
            applyVisibilityConfig(): void;
            isEnabled(): boolean;
            enabledCategories(): string[];
        } | undefined;
        TreeModule: {
            loadTreeState(): void;
            saveTreeState(): void;
            toggleTreeFolder(element: HTMLElement): void;
            loadFileTree(force?: boolean): Promise<unknown>;
            selectFile(path: string, fileName?: string): void;
            setSelectedFile(path: string | null, name?: string | null): void;
            isTreeFileCountEnabled(): boolean;
            setTreeFileCountEnabled(enabled: boolean): void;
            refreshTreeDisplay(): void;
            initTreeFileCountSetting(): void;
        } | undefined;
        graphZoomIn(): void;
        graphZoomOut(): void;
        graphZoomReset(): void;
        graphReplay(): void;
        graphToggleFilenames(): void;
        loadRelationGraphData(): void;
        refreshPendingBtnState(): void;
        semanticGraphRefresh(): void;
        semanticGraphTogglePathMode(): void;
        semanticGraphToggleRelationFilter(force?: boolean): void;
        semanticGraphFilterAll(visible: boolean): void;
        semanticGraphTogglePending(force?: boolean): void;
        semanticGraphCycleLayout(): void;
        semanticGraphExportSvg(): void;
        semanticGraphExportPng(): void;
        semanticGraphToggleScopeFilter(force?: boolean): void;
        semanticGraphToggleExportMenu(force?: boolean): void;
        showTreeContextMenu(e: MouseEvent, itemEl: HTMLElement): void;
        switchGraphMode(mode: string): void;
        ToastModule: {
            error(message: string): void;
            info(message: string): void;
            success(message: string): void;
            show(message: string, type?: string): void;
        } | undefined;
        CliToolSummary: {
            clip(text: unknown, max: number): string;
            normalizeToolName(name: string): string;
            describeCall(toolName: string, input: unknown): string;
            describeResult(toolName: string, input: unknown, result: unknown, success?: boolean): string;
            describeRunning(toolName: string, input: unknown): string;
        } | undefined;
        CliAgentModule: {
            init(): void;
            loadAgents(): Promise<any>;
            renderAgentSelector(): void;
            sendMessage(prompt: string, options?: any): Promise<any>;
            stopMessage(): void;
            startNewSession(): Promise<any>;
            handleEvent(evt: any): void;
            applySavedAgentId?(agentId: string): void;
            getSelectedAgent(): any;
            isRunning(): boolean;
            isCliAgentMode(): boolean;
        } | undefined;
        PreviewModule: PreviewModule;
        marked: any;
        d3: any;
        setSidebarStatus(status: string, message: string, spinner?: boolean): void;
        updateSidebarStats(): void;
        updateStatus(message: string): void;
        updateProgress(elementId: string, progress: number, message: string): void;
        _customConfirm(message: string): Promise<boolean>;
        hideTreeContextMenu(): void;
        revealInFinder(path: string): void;
        _topicStaleMap?: Record<string, boolean>;
        _surveyStreamText: string;
        _surveyBuffer: string;
        _surveyDisplayText: string;
        _surveyFlushTimer: number | null;
        _surveyStreamUnlisten: (() => void) | null;
    }

    /** 预览面板的渲染数据（preview.ts 组装，get_file_preview 的 RPC 结果） */
    interface PreviewData {
        path: string;
        name: string;
        type: string;
        content: string;
        contentKind: string;
        metadata?: {
            type?: string;
            size?: number;
            modified?: number;
            mime?: string;
        };
    }

    /** topic_meta RPC 返回的语义页元信息（preview.ts 的可信度元信息条） */
    interface SemanticTopicMeta {
        exists?: boolean;
        source_count?: number;
        compiled_at?: number | string;
        is_stale?: boolean;
        conflict_pending_count?: number;
    }

    interface PreviewModule {
        readonly currentPreviewData: PreviewData | null;
        readonly isPreviewActive: boolean;
        showContentView(): void;
        showPreviewView(): void;
        loadFilePreview(path: string, fileName: string): Promise<void>;
        renderPreviewContent(previewData: PreviewData): void;
        showPreviewError(title: string, message: string): void;
        closePreview(): void;
        backToContent(): void;
        updateTitlebarFileName(fileName: string, isMarkdown: boolean): void;
        showEditButton(show: boolean): void;
    }

    declare var hljs: any;
    declare var DOMPurify: any;
}