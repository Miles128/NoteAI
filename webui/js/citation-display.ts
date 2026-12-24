// ============================================================================
// citation-display.ts —— 引用来源边界展示纯函数（本地笔记 / 网页 / 结构化对象）
// 不依赖 DOM，供 assistant.ts 正文角标与底部来源卡片共用，可独立单测。
// ============================================================================

export type CitationOriginKind = 'web' | 'object' | 'local';

export function citationOriginKind(cite: any): CitationOriginKind {
    if (!cite) return 'local';
    if (cite.source_type === 'web' || cite.url) return 'web';
    if (cite.source_type === 'object') return 'object';
    return 'local';
}

export function citationRefClassName(cite: any): string {
    return 'ai-citation-ref ai-citation-ref-' + citationOriginKind(cite);
}

export function citationKindBadgeClass(cite: any): string {
    return 'ai-citation-kind ai-citation-kind-' + citationOriginKind(cite);
}

export function citationBadgeKey(cite: any): string {
    var kind = citationOriginKind(cite);
    if (kind === 'web') return 'assistant.citationBadgeWeb';
    if (kind === 'object') return 'assistant.citationBadgeObject';
    return 'assistant.citationBadgeLocal';
}

export function citationOriginLabelKey(cite: any): string {
    var kind = citationOriginKind(cite);
    if (kind === 'web') return 'assistant.citationOriginWeb';
    if (kind === 'object') return 'assistant.citationOriginObject';
    return 'assistant.citationOriginLocal';
}

export function shouldLinkifyCitationNode(ancestorTags: string[]): boolean {
    var ignored = ['CODE', 'PRE', 'A', 'SCRIPT', 'STYLE'];
    var tags = ancestorTags || [];
    for (var i = 0; i < tags.length; i++) {
        if (ignored.indexOf(String(tags[i]).toUpperCase()) !== -1) return false;
    }
    return true;
}

export interface CitationGroup {
    kind: CitationOriginKind;
    labelKey: string;
    items: any[];
}

/** 底部来源卡片按来源类型分节：只重排分组、不改组内顺序与 cite.index 原编号。 */
export function groupCitationsByOrigin(citations: any[]): CitationGroup[] {
    var groups: Record<CitationOriginKind, CitationGroup> = {
        local: { kind: 'local', labelKey: 'assistant.citationGroupLocal', items: [] },
        web: { kind: 'web', labelKey: 'assistant.citationGroupWeb', items: [] },
        object: { kind: 'object', labelKey: 'assistant.citationGroupObject', items: [] }
    };
    var list = citations || [];
    for (var i = 0; i < list.length; i++) {
        var cite = list[i];
        groups[citationOriginKind(cite)].items.push(cite);
    }
    var order: CitationOriginKind[] = ['local', 'web', 'object'];
    var result: CitationGroup[] = [];
    for (var j = 0; j < order.length; j++) {
        var g = groups[order[j]];
        if (g.items.length) result.push(g);
    }
    return result;
}

/** 只有存在多个来源分组时才显示分组小标题，单一来源类型不增加冗余标题。 */
export function shouldShowCitationGroupHeaders(groups: CitationGroup[]): boolean {
    return (groups || []).length > 1;
}
