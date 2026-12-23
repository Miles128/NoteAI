(function() { 'use strict';

// 书库 / 静态阅读器（P0）：只读取工作区 books/ 目录，不调用任何 LLM。
var _booksVisible = false;
var _books: BookSummary[] = [];
var _currentBook: BookSummary | null = null;
var _currentChapter: BookChapterCursor | null = null;
var _booksLoaded = false;
var _statusTimer: number | null = null;
var _generating = false;
var _lastProgress = 0;
var _review: BookReviewReport | null = null;
var _chatOpen = false;
var _chatHistory: BookChatMessage[] = [];
var _chatStreaming = false;
var _chatMessageEl: HTMLElement | null = null;
var _chatRawText = '';
var _autoGenerateBookId: string | null = null;

function t(key: string, fallback: string, vars?: Record<string, string | number>) {
    return window.t ? window.t(key, vars || {}) : fallback;
}

function esc(text: unknown) {
    return window.escapeHtml ? window.escapeHtml(String(text || '')) : String(text || '');
}

function errText(err: unknown): string {
    if (err && typeof err === 'object' && 'message' in err) {
        return String((err as { message?: unknown }).message);
    }
    return String(err);
}

function booksEl(id: string): HTMLElement | null {
    return document.getElementById(id);
}

function setBooksStatus(text: string) {
    if (typeof window.updateStatus === 'function') window.updateStatus(text || '');
}

function toggleBooksPanel() {
    if (_booksVisible) {
        hideBooksPanel();
    } else {
        showBooksPanel();
    }
}

function showBooksPanel() {
    var panel = booksEl('books-panel');
    if (!panel) return;
    if (window.AssistantModule && window.AssistantModule.closePage) {
        window.AssistantModule.closePage();
    }
    if (window.SemanticWorkbenchModule && window.SemanticWorkbenchModule.deactivate) {
        window.SemanticWorkbenchModule.deactivate();
    }
    var contentPanel = booksEl('content-panel');
    var previewPanel = booksEl('preview-panel');
    var graphPanel = booksEl('graph-panel');
    var pendingView = booksEl('pending-view');
    var home = booksEl('home-dashboard');
    if (contentPanel) contentPanel.style.display = 'flex';
    if (previewPanel) previewPanel.style.display = 'none';
    if (graphPanel) graphPanel.style.display = 'none';
    if (pendingView) pendingView.style.display = 'none';
    if (home) home.style.display = 'none';
    var contentArea = booksEl('content-area');
    if (contentArea) contentArea.style.display = 'none';
    if (typeof window._deactivatePendingBtn === 'function') {
        window._deactivatePendingBtn();
    }

    panel.style.display = 'flex';
    _booksVisible = true;
    if (window.ViewMode && window.ViewMode.sync) window.ViewMode.sync();
    var btn = booksEl('titlebar-books-btn');
    if (btn) btn.classList.add('active');
    loadBooks(true);
}

function closeBooksPanel() {
    var panel = booksEl('books-panel');
    if (panel) panel.style.display = 'none';
    _booksVisible = false;
    var btn = booksEl('titlebar-books-btn');
    if (btn) btn.classList.remove('active');
}

function hideBooksPanel() {
    closeBooksPanel();

    if (window.AppState && window.AppState.selectedFilePath) {
        var previewPanel = booksEl('preview-panel');
        var contentArea = booksEl('content-area');
        var contentPanel = booksEl('content-panel');
        if (contentPanel) contentPanel.style.display = 'none';
        if (contentArea) contentArea.style.display = 'none';
        if (previewPanel) previewPanel.style.display = 'flex';
    } else {
        var cp = booksEl('content-panel');
        var home = booksEl('home-dashboard');
        if (cp) cp.style.display = 'flex';
        if (home) home.style.display = '';
        if (typeof window.updateHomeStats === 'function') window.updateHomeStats();
        if (window.HomeDashboardModule && window.HomeDashboardModule.refresh) {
            window.HomeDashboardModule.refresh();
        }
    }
}

function renderBooksList() {
    var list = booksEl('books-list');
    if (!list) return;
    if (!_books.length) {
        list.innerHTML = '<div class="books-empty">' + esc(t('books.emptyLibrary', '当前工作区还没有书。把书稿放到 books/<book-id>/ 后刷新。')) + '</div>';
        return;
    }
    var html = '';
    _books.forEach(function(book: BookSummary) {
        var active = _currentBook && _currentBook.id === book.id;
        var statusText = book.status === 'published'
            ? t('books.statusPublished', '已发布')
            : (book.status === 'review' ? t('books.statusReview', '待确认') : t('books.statusDraft', '草稿'));
        html += '<button class="books-item' + (active ? ' active' : '') + '" data-book-id="' + esc(book.id) + '" onclick="BooksModule.openBook(this.dataset.bookId)">'
            + '<span class="books-item-title">' + esc(book.title) + '</span>'
            + '<span class="books-item-meta">' + esc(statusText) + ' · ' + (book.chapter_count || 0) + ' ' + esc(t('books.metaChapters', '章')) + ' · ' + (book.word_count || 0) + ' ' + esc(t('books.metaWords', '字')) + '</span>'
            + '</button>';
    });
    list.innerHTML = html;
}

function renderReaderEmpty() {
    var toc = booksEl('book-reader-toc');
    var content = booksEl('book-reader-content');
    var title = booksEl('book-reader-title');
    var chapterLabel = booksEl('book-reader-chapter-label');
    if (toc) toc.innerHTML = '';
    if (content) content.innerHTML = '<div class="book-reader-placeholder">' + esc(t('books.chooseBook', '从左侧选择一本书开始阅读。')) + '</div>';
    if (title) title.textContent = '';
    if (chapterLabel) chapterLabel.textContent = '';
    updateChapterNav();
}

function renderToc() {
    var toc = booksEl('book-reader-toc');
    if (!toc) return;
    if (!_currentBook) {
        toc.innerHTML = '';
        return;
    }
    var entries = _currentBook.toc || [];
    if (!entries.length) {
        toc.innerHTML = '<div class="books-empty">' + esc(t('books.emptyNoOutline', '还没有大纲。点击「生成大纲」开始。')) + '</div>';
        return;
    }
    var html = '<div class="book-toc-heading">' + esc(t('books.tocHeading', '目录')) + '</div>';
    entries.forEach(function(entry: BookTocEntry) {
        var active = _currentChapter && (_currentChapter.id === entry.id);
        var pending = !entry.path || entry.status === 'pending';
        if (pending) {
            html += '<div class="book-toc-item pending" title="' + esc(t('books.pendingTitle', '尚未生成')) + '">'
                + '<span class="book-toc-order">' + (entry.order || '') + '</span>'
                + '<span class="book-toc-title">' + esc(entry.title || entry.id) + '</span>'
                + '<span class="book-toc-badge">' + esc(t('books.pendingBadge', '待生成')) + '</span>'
                + '</div>';
            return;
        }
        html += '<button class="book-toc-item' + (active ? ' active' : '') + '" data-chapter-id="' + esc(entry.id) + '" onclick="BooksModule.openChapter(this.dataset.chapterId)">'
            + '<span class="book-toc-order">' + (entry.order || '') + '</span>'
            + '<span class="book-toc-title">' + esc(entry.title || entry.id) + '</span>'
            + '</button>';
    });
    toc.innerHTML = html + renderBookmarksHtml();
    updateBookmarkButton();
}

function updateBookActions() {
    var outlineBtn = booksEl('book-outline-btn');
    var genBtn = booksEl('book-generate-btn');
    var cancelBtn = booksEl('book-cancel-btn');
    var reviewBtn = booksEl('book-review-btn');
    var chatBtn = booksEl('book-chat-btn');
    var hasToc = !!(_currentBook && (_currentBook.toc || []).length);
    var hasChapters = !!(_currentBook && (_currentBook.toc || []).some(function(entry: BookTocEntry) { return !!entry.path; }));
    var hasBook = !!_currentBook;
    if (outlineBtn) outlineBtn.style.display = (hasBook && !_generating && !hasToc) ? 'inline-flex' : 'none';
    if (genBtn) genBtn.style.display = (hasBook && !_generating && hasToc) ? 'inline-flex' : 'none';
    if (cancelBtn) cancelBtn.style.display = (_generating) ? 'inline-flex' : 'none';
    if (reviewBtn) reviewBtn.style.display = (hasBook && !_generating && hasChapters) ? 'inline-flex' : 'none';
    if (chatBtn) chatBtn.style.display = (hasBook && hasChapters) ? 'inline-flex' : 'none';
    var bookmarkBtn = booksEl('book-bookmark-btn');
    var exportBtn = booksEl('book-export-btn');
    if (bookmarkBtn) bookmarkBtn.style.display = (_currentChapter) ? 'inline-flex' : 'none';
    if (exportBtn) exportBtn.style.display = (hasBook && hasChapters && !_generating) ? 'inline-flex' : 'none';
    updateBookmarkButton();
}

function showProgress(progress: number, text: string) {
    var bar = booksEl('book-progress');
    var fill = booksEl('book-progress-fill');
    var label = booksEl('book-progress-text');
    if (bar) bar.style.display = 'flex';
    var pct = Math.max(0, Math.min(100, Math.round(progress || 0)));
    if (fill) fill.style.width = pct + '%';
    if (label) label.textContent = text || t('books.generating', '生成中 {pct}%', { pct: pct });
    _lastProgress = pct;
}

function hideProgress() {
    var bar = booksEl('book-progress');
    if (bar) bar.style.display = 'none';
    _lastProgress = 0;
}

function stopStatusPolling() {
    if (_statusTimer) {
        clearInterval(_statusTimer);
        _statusTimer = null;
    }
}

function startStatusPolling() {
    stopStatusPolling();
    _statusTimer = setInterval(function() { refreshStatus(false); }, 2000);
}

function refreshStatus(fromPoll?: boolean) {
    if (!_currentBook || !window.api || !window.api.bookStatus) return Promise.resolve();
    var bookId = _currentBook.id;
    return window.api.bookStatus(bookId).then(function(result: BookStatusResult) {
        if (!result || !result.success || !_currentBook || _currentBook.id !== bookId) return;
        var wasGenerating = _generating;
        _generating = !!result.running;
        updateBookActions();
        if (_generating) {
            var state = result.state || {};
            var pct = Math.round((state.progress || 0) * 100);
            var stageText = state.stage === 'outline'
                ? t('books.stageOutline', '正在生成大纲')
                : t('books.stageWriting', '正在写书');
            var msg = state.current_chapter ? (stageText + '：' + state.current_chapter) : stageText;
            showProgress(pct, msg + ' ' + pct + '%');
            startStatusPolling();
            return;
        }
        hideProgress();
        if (wasGenerating || fromPoll === false) {
            stopStatusPolling();
            if (wasGenerating) {
                setBooksStatus(t('books.generationEnded', '生成已结束，正在刷新书稿…'));
                var shouldAuto = _autoGenerateBookId === bookId;
                _autoGenerateBookId = null;
                return openBook(bookId).then(function() {
                    if (shouldAuto && _currentBook && (_currentBook.toc || []).length) {
                        return generateAll();
                    }
                    return undefined;
                });
            }
        }
    }).catch(function(err: unknown) {
        setBooksStatus(t('books.statusReadFailed', '状态读取失败: {error}', { error: errText(err) }));
    });
}

function updateChapterNav() {
    var prev = booksEl('book-prev-chapter');
    var next = booksEl('book-next-chapter');
    var hasPrev = !!(_currentChapter && _currentChapter.prev_id);
    var hasNext = !!(_currentChapter && _currentChapter.next_id);
    if (prev) (prev as HTMLButtonElement).disabled = !hasPrev;
    if (next) (next as HTMLButtonElement).disabled = !hasNext;
}

function progressStorageKey(bookId: string) {
    return 'noteai:book-progress:' + bookId;
}

function readReadingProgress(bookId: string): ReadingProgressItem | null {
    try {
        var raw = localStorage.getItem(progressStorageKey(bookId));
        return raw ? JSON.parse(raw) as ReadingProgressItem : null;
    } catch (e) {
        return null;
    }
}

function saveReadingProgress() {
    if (!_currentBook || !_currentChapter) return;
    try {
        localStorage.setItem(progressStorageKey(_currentBook.id), JSON.stringify({
            chapter_id: _currentChapter.id,
            updated_at: Date.now()
        }));
    } catch (e) {
        // localStorage 不可用时忽略，阅读不受影响。
    }
}

function renderReaderProgress() {
    var el = booksEl('book-reader-progress');
    if (!el) return;
    if (!_currentBook || !_currentChapter) {
        el.textContent = '';
        return;
    }
    var entries = (_currentBook.toc || []).filter(function(entry: BookTocEntry) { return !!entry.path; });
    var index = -1;
    for (var i = 0; i < entries.length; i++) {
        if (entries[i].id === _currentChapter.id) { index = i; break; }
    }
    if (index < 0 || !entries.length) {
        el.textContent = '';
        return;
    }
    var pct = Math.round((index + 1) / entries.length * 100);
    el.textContent = t('books.readerProgress', '第 {current}/{total} 章 · {pct}%', {
        current: index + 1,
        total: entries.length,
        pct: pct
    });
}

function bookmarksStorageKey(bookId: string) {
    return 'noteai:book-bookmarks:' + bookId;
}

function readBookmarks(bookId: string): BookmarkItem[] {
    try {
        var raw = localStorage.getItem(bookmarksStorageKey(bookId));
        var parsed = raw ? JSON.parse(raw) : [];
        return Array.isArray(parsed) ? parsed as BookmarkItem[] : [];
    } catch (e) {
        return [];
    }
}

function writeBookmarks(bookId: string, items: BookmarkItem[]) {
    try {
        localStorage.setItem(bookmarksStorageKey(bookId), JSON.stringify(items));
    } catch (e) {
        // localStorage 不可用时忽略，书签只在本次会话内生效。
    }
}

function isCurrentChapterBookmarked() {
    if (!_currentBook || !_currentChapter) return false;
    var chapterId = _currentChapter.id;
    return readBookmarks(_currentBook.id).some(function(item: BookmarkItem) {
        return item.chapter_id === chapterId;
    });
}

function updateBookmarkButton() {
    var btn = booksEl('book-bookmark-btn');
    if (!btn) return;
    var marked = isCurrentChapterBookmarked();
    btn.textContent = marked ? '★' : '☆';
    btn.classList.toggle('is-active', marked);
    btn.title = marked ? t('books.removeBookmark', '移除书签') : t('books.bookmark', '书签');
}

function renderBookmarksHtml() {
    if (!_currentBook) return '';
    var items = readBookmarks(_currentBook.id);
    if (!items.length) return '';
    var html = '<div class="book-toc-heading book-toc-heading-bookmarks">' + esc(t('books.bookmarksHeading', '书签')) + '</div>';
    items.forEach(function(item: BookmarkItem) {
        html += '<div class="book-toc-item book-bookmark-item">'
            + '<button class="book-bookmark-open" type="button" data-chapter-id="' + esc(item.chapter_id) + '" onclick="BooksModule.openChapter(this.dataset.chapterId)">'
            + '<span class="book-toc-title">' + esc(item.title || item.chapter_id) + '</span>'
            + '</button>'
            + '<button class="book-bookmark-remove" type="button" data-chapter-id="' + esc(item.chapter_id) + '" title="' + esc(t('books.removeBookmark', '移除书签')) + '" onclick="BooksModule.toggleBookmark(this.dataset.chapterId)">×</button>'
            + '</div>';
    });
    return html;
}

function toggleBookmark(chapterIdOverride?: string) {
    if (!_currentBook) return;
    var chapterId = String(chapterIdOverride || (_currentChapter && _currentChapter.id) || '').trim();
    if (!chapterId) return;
    var bookId = _currentBook.id;
    var items = readBookmarks(bookId);
    var existing = items.filter(function(item: BookmarkItem) { return item.chapter_id === chapterId; })[0];
    if (existing) {
        items = items.filter(function(item: BookmarkItem) { return item.chapter_id !== chapterId; });
        setBooksStatus(t('books.bookmarkRemoved', '已移除书签'));
    } else {
        var entry = (_currentBook.toc || []).filter(function(item: BookTocEntry) { return item.id === chapterId; })[0];
        items.push({
            chapter_id: chapterId,
            title: (entry && entry.title) || chapterId,
            created_at: Date.now()
        });
        setBooksStatus(t('books.bookmarkAdded', '已添加书签'));
    }
    writeBookmarks(bookId, items);
    renderToc();
}

function exportMarkdown() {
    if (!_currentBook || !window.api || !window.api.bookExportMarkdown) return Promise.resolve();
    var bookId = _currentBook.id;
    setBooksStatus(t('books.exporting', '正在导出 Markdown…'));
    return window.api.bookExportMarkdown(bookId).then(function(result: BookExportResult) {
        if (!result || !result.success) {
            setBooksStatus((result && result.message) || t('books.exportEmpty', '这本书还没有可导出的章节'));
            return;
        }
        setBooksStatus(t('books.exported', '已导出：{path}', { path: result.file_path || '' }));
        if (window.api && window.api.revealInFinder && result.absolute_path) {
            window.api.revealInFinder(result.absolute_path).catch(function() {});
        }
    }).catch(function(err: unknown) {
        setBooksStatus(t('books.exportFailed', '导出失败: {error}', { error: errText(err) }));
    });
}

function askSelection(text: string) {
    var selected = String(text || '').trim();
    if (!selected) return;
    openChat();
    var input = booksEl('book-chat-input') as HTMLTextAreaElement | null;
    if (!input) return;
    input.value = t('books.selectionPrompt', '请解释并补充这段内容：') + '\n\n' + selected;
    var inputEl = input;
    setTimeout(function() {
        inputEl.focus();
        inputEl.setSelectionRange(inputEl.value.length, inputEl.value.length);
    }, 0);
}

function locateChapterHeading(heading: string) {
    var scroller = booksEl('book-reader-scroll');
    var target = (heading || '').trim().toLowerCase();
    if (!scroller || !target) return;
    var scrollerEl = scroller;
    var attempts = 0;
    var timer = setInterval(function() {
        attempts += 1;
        var nodes = scrollerEl.querySelectorAll('h1,h2,h3,h4,h5,h6');
        var found: Element | null = null;
        for (var i = 0; i < nodes.length; i++) {
            var text = (nodes[i].textContent || '').trim().toLowerCase();
            if (text === target || (target.length > 3 && text.indexOf(target) >= 0)) {
                found = nodes[i];
                break;
            }
        }
        if (found) {
            var foundEl: Element = found;
            foundEl.scrollIntoView({ block: 'center' });
            foundEl.classList.add('book-locate-highlight');
            setTimeout(function() { foundEl.classList.remove('book-locate-highlight'); }, 1500);
            clearInterval(timer);
        } else if (attempts > 12) {
            clearInterval(timer);
        }
    }, 300);
}

function extractFootnoteDefinitions(body: string) {
    var defs: Record<string, string> = {};
    var lines: string[] = [];
    String(body || '').split(/\r?\n/).forEach(function(line) {
        var match = line.match(/^\[\^(\d+)\]:\s*(.+)$/);
        if (match) {
            defs[match[1]] = match[2].trim();
        } else {
            lines.push(line);
        }
    });
    return { body: lines.join('\n'), defs: defs };
}

function splitFootnoteSource(raw: string) {
    var value = String(raw || '');
    var sep = value.indexOf(' · ');
    if (sep < 0) return { path: '', title: value };
    return { path: value.slice(0, sep).trim(), title: value.slice(sep + 3).trim() };
}

function decorateFootnotes(root: HTMLElement, defs: Record<string, string>, chapterId: string) {
    var numbers = Object.keys(defs || {});
    if (!root || !numbers.length) return;
    var used: Record<string, boolean> = {};
    var nodes: Node[] = [];
    var walker = document.createTreeWalker(root, NodeFilter.SHOW_TEXT, {
        acceptNode: function(node: Node) {
            var parent = node.parentElement;
            if (!parent || parent.closest('pre, code, a, .book-footnotes')) return NodeFilter.FILTER_REJECT;
            return /\[\^\d+\]/.test(node.nodeValue || '') ? NodeFilter.FILTER_ACCEPT : NodeFilter.FILTER_REJECT;
        }
    });
    while (walker.nextNode()) nodes.push(walker.currentNode);

    nodes.forEach(function(node: Node) {
        var text = node.nodeValue || '';
        var pattern = /\[\^(\d+)\]/g;
        var fragment = document.createDocumentFragment();
        var lastIndex = 0;
        var match: RegExpExecArray | null;
        while ((match = pattern.exec(text))) {
            var number = match[1];
            if (!defs[number]) continue;
            if (match.index > lastIndex) {
                fragment.appendChild(document.createTextNode(text.slice(lastIndex, match.index)));
            }
            var ref = document.createElement('sup');
            ref.className = 'book-footnote-ref';
            ref.textContent = '[' + number + ']';
            ref.title = defs[number];
            ref.setAttribute('data-footnote', number);
            ref.addEventListener('click', (function(targetNumber: string) {
                return function() {
                    var target = root.querySelector('#book-fn-' + chapterId + '-' + targetNumber);
                    if (!target) return;
                    var targetEl = target;
                    targetEl.scrollIntoView({ block: 'center' });
                    targetEl.classList.add('book-locate-highlight');
                    setTimeout(function() { targetEl.classList.remove('book-locate-highlight'); }, 1500);
                };
            })(number));
            fragment.appendChild(ref);
            used[number] = true;
            lastIndex = pattern.lastIndex;
        }
        if (!fragment.childNodes.length) return;
        if (lastIndex < text.length) {
            fragment.appendChild(document.createTextNode(text.slice(lastIndex)));
        }
        if (node.parentNode) node.parentNode.replaceChild(fragment, node);
    });

    var ordered = Object.keys(used).sort(function(a: string, b: string) { return Number(a) - Number(b); });
    if (!ordered.length) return;

    var section = document.createElement('div');
    section.className = 'book-footnotes';
    var heading = document.createElement('div');
    heading.className = 'book-footnotes-heading';
    heading.textContent = t('books.footnotesHeading', '脚注');
    section.appendChild(heading);

    ordered.forEach(function(number: string) {
        var item = document.createElement('div');
        item.className = 'book-footnote-item';
        item.id = 'book-fn-' + chapterId + '-' + number;
        var index = document.createElement('span');
        index.className = 'book-footnote-index';
        index.textContent = '[' + number + ']';
        var bodyEl = document.createElement('span');
        bodyEl.className = 'book-footnote-body';
        var source = splitFootnoteSource(defs[number]);
        if (source.path) {
            var link = document.createElement('button');
            link.type = 'button';
            link.className = 'book-footnote-source';
            link.textContent = source.title || source.path;
            link.title = source.path;
            link.addEventListener('click', function() {
                openCitation({ file_path: source.path, heading: source.title });
            });
            bodyEl.appendChild(link);
        } else {
            bodyEl.textContent = defs[number];
        }
        item.appendChild(index);
        item.appendChild(bodyEl);
        var back = document.createElement('button');
        back.type = 'button';
        back.className = 'book-footnote-back';
        back.textContent = '↩';
        back.title = t('books.backToText', '返回正文');
        back.addEventListener('click', function() {
            var refs = root.querySelectorAll('.book-footnote-ref[data-footnote="' + number + '"]');
            var first = refs && refs.length ? refs[0] : null;
            if (!first) return;
            var firstEl = first;
            firstEl.scrollIntoView({ block: 'center' });
            firstEl.classList.add('book-locate-highlight');
            setTimeout(function() { firstEl.classList.remove('book-locate-highlight'); }, 1500);
        });
        item.appendChild(back);
        section.appendChild(item);
    });
    root.appendChild(section);
}

function renderChapter(payload: BookChapterResult) {
    var content = booksEl('book-reader-content');
    var title = booksEl('book-reader-title');
    var chapterLabel = booksEl('book-reader-chapter-label');
    if (!content) return;
    var chapter = payload && payload.chapter ? payload.chapter : null;
    _currentChapter = chapter ? {
        id: chapter.id,
        prev_id: payload.prev_id || null,
        next_id: payload.next_id || null,
    } : null;
    if (!chapter) {
        content.innerHTML = '<div class="book-reader-placeholder">' + esc(t('books.chapterMissing', '章节不存在。')) + '</div>';
        renderReaderProgress();
        updateChapterNav();
        return;
    }
    if (title) title.textContent = _currentBook ? (_currentBook.title || '') : '';
    if (chapterLabel) chapterLabel.textContent = chapter.title || '';
    var body = chapter.content || '';
    var split = extractFootnoteDefinitions(body);
    var render = window.EditorModule && window.EditorModule.renderMarkdownPreview;
    if (render && typeof window.marked !== 'undefined') {
        content.innerHTML = render(split.body);
        decorateFootnotes(content, split.defs, chapter.id);
    } else {
        content.innerHTML = '<pre>' + esc(body) + '</pre>';
    }
    var list = booksEl('books-list');
    renderToc();
    if (list) renderBooksList();
    updateChapterNav();
    renderReaderProgress();
    saveReadingProgress();
    var scroller = booksEl('book-reader-scroll');
    if (scroller) scroller.scrollTop = 0;
}

function openChapter(chapterId: string, heading?: string) {
    if (!_currentBook || !window.api || !window.api.bookChapter) return Promise.resolve();
    var bookId = _currentBook.id;
    var ensure = window.ensureMarkedConfigured ? window.ensureMarkedConfigured() : Promise.resolve(true);
    return Promise.resolve(ensure).then(function() {
        return window.api.bookChapter(bookId, chapterId);
    }).then(function(result: BookChapterResult) {
        if (!result || !result.success) {
            setBooksStatus((result && result.message) || t('books.chapterReadFailed', '章节读取失败'));
            return;
        }
        renderChapter(result);
        if (heading) locateChapterHeading(heading);
    }).catch(function(err: unknown) {
        setBooksStatus(t('books.chapterReadFailedWith', '章节读取失败: {error}', { error: errText(err) }));
    });
}

function openBook(bookId: string) {
    if (!window.api || !window.api.bookGet) return Promise.resolve();
    setBooksStatus(t('books.openingBook', '正在打开书籍…'));
    return window.api.bookGet(bookId).then(function(result: BookDetailResult) {
        if (!result || !result.success) {
            setBooksStatus((result && result.message) || t('books.bookReadFailed', '书籍读取失败'));
            return;
        }
        var previousId = _currentBook ? _currentBook.id : null;
        if (previousId && previousId !== result.book.id) resetChatState();
        _currentBook = result.book;
        _currentChapter = null;
        renderBooksList();
        renderToc();
        renderReaderProgress();
        updateBookActions();
        var title = booksEl('book-reader-title');
        var chapterLabel = booksEl('book-reader-chapter-label');
        if (title) title.textContent = _currentBook.title || '';
        if (chapterLabel) chapterLabel.textContent = _currentBook.subtitle || '';
        var entries = _currentBook.toc || [];
        var firstReadable = entries.filter(function(entry: BookTocEntry) { return !!entry.path; })[0];
        var stored = readReadingProgress(_currentBook.id);
        var storedChapterId = stored ? stored.chapter_id : '';
        var storedEntry = firstReadable && storedChapterId
            ? entries.filter(function(entry: BookTocEntry) { return !!entry.path && entry.id === storedChapterId; })[0]
            : null;
        var targetChapter = storedEntry || firstReadable;
        if (!entries.length) {
            var content = booksEl('book-reader-content');
            if (content) content.innerHTML = '<div class="book-reader-placeholder">' + esc(t('books.emptyOutlineHint', '还没有大纲。点击上方「生成大纲」，AI 会基于素材规划章节。')) + '</div>';
            updateChapterNav();
            setBooksStatus(t('books.bookOpened', '书籍已打开'));
            refreshStatus(false);
            return;
        }
        if (!firstReadable) {
            var pendingContent = booksEl('book-reader-content');
            if (pendingContent) pendingContent.innerHTML = '<div class="book-reader-placeholder">' + esc(t('books.outlinePendingHint', '大纲已生成，正文还未开始。点击上方「开始写书」全自动生成章节。')) + '</div>';
            updateChapterNav();
            setBooksStatus(t('books.bookOpened', '书籍已打开'));
            refreshStatus(false);
            return;
        }
        setBooksStatus(t('books.bookOpened', '书籍已打开'));
        refreshStatus(false);
        return openChapter(targetChapter.id);
    }).catch(function(err: unknown) {
        setBooksStatus(t('books.bookReadFailedWith', '书籍读取失败: {error}', { error: errText(err) }));
    });
}

function prevChapter() {
    if (!_currentChapter || !_currentChapter.prev_id) return Promise.resolve();
    return openChapter(_currentChapter.prev_id);
}

function nextChapter() {
    if (!_currentChapter || !_currentChapter.next_id) return Promise.resolve();
    return openChapter(_currentChapter.next_id);
}

function generateOutline() {
    if (!_currentBook || !window.api || !window.api.bookOutlineGenerate) return Promise.resolve();
    _generating = true;
    updateBookActions();
    showProgress(0, t('books.outlining', '正在生成大纲…'));
    setBooksStatus(t('books.outlining', '正在生成大纲…'));
    return window.api.bookOutlineGenerate(_currentBook.id).then(function(result: BookActionResult) {
        if (!result || !result.success) {
            _generating = false;
            hideProgress();
            updateBookActions();
            setBooksStatus((result && result.message) || t('books.outlineStartFailed', '大纲生成启动失败'));
            return;
        }
        startStatusPolling();
        // 立即拉一次状态，尽快显示当前阶段。
        refreshStatus(false);
    }).catch(function(err: unknown) {
        _generating = false;
        hideProgress();
        updateBookActions();
        setBooksStatus(t('books.outlineFailed', '大纲生成失败: {error}', { error: errText(err) }));
    });
}

function generateAll() {
    if (!_currentBook || !window.api || !window.api.bookGenerateAll) return Promise.resolve();
    _generating = true;
    updateBookActions();
    showProgress(0, t('books.writing', '正在写书…'));
    setBooksStatus(t('books.writing', '正在写书…'));
    return window.api.bookGenerateAll(_currentBook.id).then(function(result: BookActionResult) {
        if (!result || !result.success) {
            _generating = false;
            hideProgress();
            updateBookActions();
            setBooksStatus((result && result.message) || t('books.writeStartFailed', '开始写书失败'));
            return;
        }
        startStatusPolling();
        refreshStatus(false);
    }).catch(function(err: unknown) {
        _generating = false;
        hideProgress();
        updateBookActions();
        setBooksStatus(t('books.writeFailed', '写书失败: {error}', { error: errText(err) }));
    });
}

function cancelGeneration() {
    if (!_currentBook || !window.api || !window.api.bookCancelGeneration) return Promise.resolve();
    setBooksStatus(t('books.stopping', '正在停止生成…'));
    return window.api.bookCancelGeneration(_currentBook.id).then(function(result: BookActionResult) {
        if (!result || !result.success) {
            setBooksStatus((result && result.message) || t('books.stopFailed', '停止失败'));
            return;
        }
        setBooksStatus(result.running ? t('books.stopRequested', '已请求停止，等待当前步骤结束…') : t('books.noRunningTask', '当前没有生成任务'));
    }).catch(function(err: unknown) {
        setBooksStatus(t('books.stopFailedWith', '停止失败: {error}', { error: errText(err) }));
    });
}

function renderReview() {
    var summaryEl = booksEl('books-review-summary');
    var itemsEl = booksEl('books-review-items');
    var statusEl = booksEl('books-review-status');
    var publishBtn = booksEl('book-publish-btn') as HTMLButtonElement | null;
    var summary = (_review && _review.summary) || {};
    var items = (_review && _review.items) || [];
    if (summaryEl) {
        summaryEl.textContent = t('books.reviewSummary', '共 {chapters} 章，已写 {written} 章，{words} 字；引用 {resolved}/{total}；错误 {errors}，警告 {warnings}', {
            chapters: summary.chapter_count || 0,
            written: summary.written || 0,
            words: summary.word_count || 0,
            resolved: summary.citation_resolved || 0,
            total: summary.citation_total || 0,
            errors: summary.errors || 0,
            warnings: summary.warnings || 0
        });
    }
    if (itemsEl) {
        if (!items.length) {
            itemsEl.innerHTML = '<div class="books-review-empty">' + esc(t('books.reviewEmpty', '未发现需要处理的问题。')) + '</div>';
        } else {
            var html = '';
            items.forEach(function(item: BookReviewItem) {
                var level = item.level === 'error' ? t('books.levelError', '错误') : t('books.levelWarning', '警告');
                html += '<div class="books-review-item ' + (item.level === 'error' ? 'error' : 'warning') + '">'
                    + '<span class="books-review-level">' + esc(level) + '</span>'
                    + '<span class="books-review-message">' + esc(item.message) + '</span>'
                    + '</div>';
            });
            itemsEl.innerHTML = html;
        }
    }
    var published = !!(_currentBook && _currentBook.status === 'published');
    var publishable = !!summary.publishable && !published;
    if (publishBtn) {
        publishBtn.disabled = !publishable;
        publishBtn.textContent = published ? t('books.publishedLabel', '已发布') : t('books.publish', '确认发布');
    }
    if (statusEl) {
        statusEl.textContent = published
            ? t('books.publishedHint', '该书已发布')
            : (summary.publishable
                ? t('books.publishableHint', '审校通过，可发布')
                : t('books.unpublishableHint', '存在错误项，暂不能发布'));
    }
}

function openReview() {
    if (!_currentBook || !window.api || !window.api.bookReview) return Promise.resolve();
    setBooksStatus(t('books.reviewing', '正在生成审校报告…'));
    return window.api.bookReview(_currentBook.id).then(function(result: BookReviewReport) {
        if (!result || !result.success) {
            setBooksStatus((result && result.message) || t('books.reviewFailed', '审校失败'));
            return;
        }
        _review = result;
        renderReview();
        var overlay = booksEl('books-review-overlay');
        if (overlay) overlay.style.display = 'flex';
        setBooksStatus(t('books.reviewDone', '审校报告已生成'));
    }).catch(function(err: unknown) {
        setBooksStatus(t('books.reviewFailedWith', '审校失败: {error}', { error: errText(err) }));
    });
}

function closeReview() {
    var overlay = booksEl('books-review-overlay');
    if (overlay) overlay.style.display = 'none';
}

function publishBook() {
    if (!_currentBook || !window.api || !window.api.bookPublish) return Promise.resolve();
    var summary = (_review && _review.summary) || {};
    if (!summary.publishable) {
        setBooksStatus(t('books.reviewBlocked', '审校未通过，无法发布'));
        return Promise.resolve();
    }
    var title = _currentBook.title || _currentBook.id;
    if (!window.confirm(t('books.confirmPublish', '确认发布《{title}》？发布后书稿会进入问答索引。', { title: title }))) {
        return Promise.resolve();
    }
    setBooksStatus(t('books.publishing', '正在发布…'));
    var bookId = _currentBook.id;
    return window.api.bookPublish(bookId).then(function(result: BookActionResult) {
        if (!result || !result.success) {
            setBooksStatus((result && result.message) || t('books.publishFailed', '发布失败'));
            return;
        }
        closeReview();
        _booksLoaded = false;
        setBooksStatus(result.index_rebuild_started
            ? t('books.publishedIndexing', '已发布，正在重建书籍索引…')
            : t('books.publishedDone', '已发布'));
        return loadBooks(true).then(function() { return openBook(bookId); });
    }).catch(function(err: unknown) {
        setBooksStatus(t('books.publishFailedWith', '发布失败: {error}', { error: errText(err) }));
    });
}

function chatMessagesEl() {
    return booksEl('book-chat-messages');
}

function scrollChatToBottom() {
    var messages = chatMessagesEl();
    if (messages) messages.scrollTop = messages.scrollHeight;
}

function resetChatState() {
    _chatHistory = [];
    _chatStreaming = false;
    _chatMessageEl = null;
    _chatRawText = '';
    var messages = chatMessagesEl();
    if (messages) {
        messages.innerHTML = '<div class="book-chat-empty">' + esc(t('books.chatEmpty', '基于当前书稿提问，回答会标注可跳转的章节与素材引用。')) + '</div>';
    }
}

function appendChatMessage(role: string, text: string) {
    var messages = chatMessagesEl();
    if (!messages) return null;
    var empty = messages.querySelector('.book-chat-empty');
    if (empty && empty.parentNode) empty.parentNode.removeChild(empty);
    var msg = document.createElement('div');
    msg.className = 'book-chat-msg ' + role;
    var body = document.createElement('div');
    body.className = 'book-chat-body';
    body.textContent = text;
    msg.appendChild(body);
    messages.appendChild(msg);
    scrollChatToBottom();
    return msg;
}

function toggleChat() {
    if (_chatOpen) closeChat();
    else openChat();
}

function openChat() {
    var pane = booksEl('book-chat-pane');
    if (pane) pane.style.display = 'flex';
    _chatOpen = true;
    var input = booksEl('book-chat-input') as HTMLTextAreaElement | null;
    if (input) {
        var inputEl = input;
        setTimeout(function() { inputEl.focus(); }, 0);
    }
}

function closeChat() {
    var pane = booksEl('book-chat-pane');
    if (pane) pane.style.display = 'none';
    _chatOpen = false;
}

function renderChatCitations(msg: HTMLElement | null, citations: RagCitation[]) {
    if (!msg || !citations || !citations.length) return;
    var list = document.createElement('div');
    list.className = 'book-chat-citations';
    citations.forEach(function(cite: RagCitation) {
        var btn = document.createElement('button');
        btn.type = 'button';
        btn.className = 'book-chat-citation';
        var index = document.createElement('span');
        index.className = 'book-chat-citation-index';
        index.textContent = String(cite.index);
        btn.appendChild(index);
        var label = document.createElement('span');
        label.className = 'book-chat-citation-label';
        label.textContent = cite.source_label || cite.file_name || cite.file_path || '';
        btn.appendChild(label);
        btn.addEventListener('click', function() { openCitation(cite); });
        list.appendChild(btn);
    });
    msg.appendChild(list);
}

function locatePreviewHeading(sectionTitle: string) {
    var target = (sectionTitle || '').trim().toLowerCase();
    if (!target) return;
    var attempts = 0;
    var timer = setInterval(function() {
        attempts += 1;
        var root = booksEl('preview-content');
        if (!root) {
            if (attempts > 12) clearInterval(timer);
            return;
        }
        var nodes = root.querySelectorAll('h1,h2,h3,h4,h5,h6,p');
        var found: Element | null = null;
        for (var i = 0; i < nodes.length; i++) {
            var text = (nodes[i].textContent || '').trim().toLowerCase();
            if (text === target || (target.length > 3 && text.indexOf(target) >= 0)) {
                found = nodes[i];
                break;
            }
        }
        if (found) {
            var foundEl: Element = found;
            foundEl.scrollIntoView({ block: 'center' });
            foundEl.classList.add('book-locate-highlight');
            setTimeout(function() { foundEl.classList.remove('book-locate-highlight'); }, 1500);
            clearInterval(timer);
        } else if (attempts > 12) {
            clearInterval(timer);
        }
    }, 300);
}

function openCitation(citation: BookCitation) {
    if (!citation) return;
    var heading = citation.heading || citation.section_title || '';
    if (citation.source_type === 'book' && citation.chapter_id) {
        openChapter(citation.chapter_id, heading);
        return;
    }
    if (!citation.file_path) return;
    hideBooksPanel();
    if (window.TreeModule && window.TreeModule.selectFile) {
        window.TreeModule.selectFile(citation.file_path, citation.file_name || '');
        locatePreviewHeading(heading);
    }
}

function handleBookChatEvent(evt: Event) {
    var detail = (evt as CustomEvent<BookChatEventDetail>).detail;
    var data: BookChatEventDetail = detail || { type: '' };
    if (data.type === 'book_chat_chunk') {
        if (!_chatStreaming || !_chatMessageEl) return;
        _chatRawText += String(data.token || '');
        var body = _chatMessageEl.querySelector('.book-chat-body');
        if (body) body.textContent = _chatRawText;
        scrollChatToBottom();
        return;
    }
    if (!_chatMessageEl) return;
    if (data.type === 'book_chat_done') {
        _chatStreaming = false;
        var answer = String(data.answer || _chatRawText || '');
        var doneBody = _chatMessageEl.querySelector('.book-chat-body');
        if (doneBody) {
            var render = window.EditorModule && window.EditorModule.renderMarkdownPreview;
            if (render && typeof window.marked !== 'undefined') doneBody.innerHTML = render(answer);
            else doneBody.textContent = answer;
        }
        _chatMessageEl.classList.remove('typing');
        _chatHistory.push({ role: 'assistant', content: answer });
        renderChatCitations(_chatMessageEl, data.citations || []);
        _chatMessageEl = null;
        _chatRawText = '';
        scrollChatToBottom();
        return;
    }
    if (data.type === 'book_chat_error') {
        _chatStreaming = false;
        _chatMessageEl.classList.remove('typing');
        _chatMessageEl.classList.add('error');
        var errBody = _chatMessageEl.querySelector('.book-chat-body');
        if (errBody) errBody.textContent = data.message || t('books.chatFailed', '问答失败');
        _chatMessageEl = null;
        _chatRawText = '';
        scrollChatToBottom();
    }
}

function sendChat() {
    if (!_currentBook || _chatStreaming || !window.api || !window.api.bookChat) return Promise.resolve();
    var input = booksEl('book-chat-input') as HTMLTextAreaElement | null;
    var question = input ? input.value.trim() : '';
    if (!question) return Promise.resolve();
    var scopeEl = booksEl('book-chat-scope') as HTMLSelectElement | null;
    var scope = scopeEl ? scopeEl.value : 'chapter';
    if (input) input.value = '';

    appendChatMessage('user', question);
    var history = _chatHistory.slice(-6).map(function(message: BookChatMessage) {
        return { role: message.role, content: String(message.content || '').slice(0, 1200) };
    });
    _chatHistory.push({ role: 'user', content: question });

    _chatStreaming = true;
    _chatRawText = '';
    _chatMessageEl = appendChatMessage('assistant', '');
    if (_chatMessageEl) _chatMessageEl.classList.add('typing');

    var bookId = _currentBook.id;
    return window.api.bookChat({
        book_id: bookId,
        chapter_id: _currentChapter ? _currentChapter.id : '',
        scope: scope,
        session_id: 'book:' + bookId,
        question: question,
        history: history
    }).then(function(result: BookActionResult) {
        if (result && result.success === false) {
            _chatStreaming = false;
            if (_chatMessageEl) {
                _chatMessageEl.classList.remove('typing');
                _chatMessageEl.classList.add('error');
                var body = _chatMessageEl.querySelector('.book-chat-body');
                if (body) body.textContent = result.message || t('books.chatStartFailed', '问答启动失败');
                _chatMessageEl = null;
            }
        }
    }).catch(function(err: unknown) {
        _chatStreaming = false;
        if (_chatMessageEl) {
            _chatMessageEl.classList.remove('typing');
            _chatMessageEl.classList.add('error');
            var body = _chatMessageEl.querySelector('.book-chat-body');
            if (body) body.textContent = t('books.chatFailedWith', '问答失败: {error}', { error: errText(err) });
            _chatMessageEl = null;
        }
    });
}

function createBookPrompt() {
    var overlay = booksEl('books-create-overlay');
    if (!overlay) return;
    overlay.style.display = 'flex';
    var input = booksEl('book-create-title') as HTMLInputElement | null;
    if (input) {
        var titleInput = input;
        titleInput.value = '';
        setTimeout(function() { titleInput.focus(); }, 0);
    }
    var topic = booksEl('book-create-topic') as HTMLInputElement | null;
    if (topic) topic.value = '';
}

function createFromTopic(topic: string) {
    var name = String(topic || '').trim();
    if (!name) return Promise.resolve();
    if (!_booksVisible) showBooksPanel();
    var titleInput = booksEl('book-create-title') as HTMLInputElement | null;
    var topicInput = booksEl('book-create-topic') as HTMLInputElement | null;
    if (titleInput) titleInput.value = name;
    if (topicInput) topicInput.value = name;
    setBooksStatus(t('books.creatingFromTopic', '正在基于「{topic}」成书…', { topic: name }));
    return submitCreate(true);
}

function cancelCreate() {
    var overlay = booksEl('books-create-overlay');
    if (overlay) overlay.style.display = 'none';
}

function submitCreate(auto?: boolean) {
    var titleInput = booksEl('book-create-title') as HTMLInputElement | null;
    var topicInput = booksEl('book-create-topic') as HTMLInputElement | null;
    var styleInput = booksEl('book-create-style') as HTMLSelectElement | null;
    var wordsInput = booksEl('book-create-words') as HTMLInputElement | null;
    var title = titleInput ? titleInput.value.trim() : '';
    if (!title) {
        setBooksStatus(t('books.needTitle', '请输入书名'));
        return Promise.resolve();
    }
    var topic = topicInput ? topicInput.value.trim() : '';
    var payload = {
        title: title,
        style: styleInput ? styleInput.value : '',
        target_words: wordsInput ? parseInt(wordsInput.value, 10) || 30000 : 30000,
        source_scope: {
            topics: topic ? [topic] : [],
            tags: [],
            files: [],
            use_surveys: true
        }
    };
    if (!window.api || !window.api.bookCreate) return Promise.resolve();
    return window.api.bookCreate(payload).then(function(result: BookDetailResult) {
        if (!result || !result.success) {
            setBooksStatus((result && result.message) || t('books.createFailed', '创建失败'));
            return;
        }
        cancelCreate();
        _booksLoaded = false;
        setBooksStatus(t('books.created', '书籍已创建'));
        var bookId = result.book.id;
        return loadBooks(true).then(function() {
            return openBook(bookId);
        }).then(function() {
            if (!auto) return undefined;
            _autoGenerateBookId = bookId;
            return generateOutline();
        });
    }).catch(function(err: unknown) {
        setBooksStatus(t('books.createFailedWith', '创建失败: {error}', { error: errText(err) }));
    });
}

function loadBooks(force?: boolean) {
    if (!window.api || !window.api.bookList) {
        setBooksStatus(t('books.apiUnavailable', '书库接口不可用'));
        return Promise.resolve();
    }
    if (_booksLoaded && !force) return Promise.resolve();
    return window.api.bookList().then(function(result: BookListResult) {
        if (!result || !result.success) {
            _books = [];
            renderBooksList();
            setBooksStatus((result && result.message) || t('books.loadFailed', '书库读取失败'));
            return;
        }
        _books = result.books || [];
        _booksLoaded = true;
        renderBooksList();
        if (!_books.length) {
            _currentBook = null;
            renderReaderEmpty();
            setBooksStatus(t('books.noBooks', '当前工作区还没有书'));
        }
    }).catch(function(err: unknown) {
        _books = [];
        renderBooksList();
        setBooksStatus(t('books.loadFailedWith', '书库读取失败: {error}', { error: errText(err) }));
    });
}

function resetForWorkspaceChange() {
    stopStatusPolling();
    _generating = false;
    _books = [];
    _currentBook = null;
    _currentChapter = null;
    _booksLoaded = false;
    _review = null;
    _autoGenerateBookId = null;
    resetChatState();
    hideProgress();
    cancelCreate();
    closeReview();
    closeChat();
    renderBooksList();
    renderReaderEmpty();
    updateBookActions();
    if (_booksVisible) loadBooks(true);
}

function initBooks() {
    renderBooksList();
    renderReaderEmpty();
    // 切换工作区后书库需要重新读取；切换动作由工作区模块完成后触发该事件。
    window.addEventListener('noteai:workspace-changed', resetForWorkspaceChange);
    document.addEventListener('book_chat_chunk', handleBookChatEvent);
    document.addEventListener('book_chat_done', handleBookChatEvent);
    document.addEventListener('book_chat_error', handleBookChatEvent);
    var chatInput = booksEl('book-chat-input');
    if (chatInput) {
        chatInput.addEventListener('keydown', function(event: KeyboardEvent) {
            if (event.key === 'Enter' && !event.shiftKey) {
                event.preventDefault();
                sendChat();
            }
        });
    }
    if (window.ensureMarkedConfigured) {
        window.ensureMarkedConfigured().catch(function() {});
    }
}

window.BooksModule = {
    init: initBooks,
    toggle: toggleBooksPanel,
    show: showBooksPanel,
    hide: hideBooksPanel,
    close: closeBooksPanel,
    loadBooks: loadBooks,
    openBook: openBook,
    openChapter: openChapter,
    prevChapter: prevChapter,
    nextChapter: nextChapter,
    generateOutline: generateOutline,
    generateAll: generateAll,
    cancelGeneration: cancelGeneration,
    createBookPrompt: createBookPrompt,
    createFromTopic: createFromTopic,
    cancelCreate: cancelCreate,
    submitCreate: submitCreate,
    refreshStatus: refreshStatus,
    openReview: openReview,
    closeReview: closeReview,
    publishBook: publishBook,
    toggleChat: toggleChat,
    closeChat: closeChat,
    sendChat: sendChat,
    askSelection: askSelection,
    toggleBookmark: toggleBookmark,
    exportMarkdown: exportMarkdown,
    openCitation: openCitation,
    reset: resetForWorkspaceChange,
};
window.toggleBooksPanel = toggleBooksPanel;

})();
