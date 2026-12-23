const QUOTE_CONTAINER_SELECTOR =
    '[data-testid="quoteTweet"], [data-testid="tweet"], article, blockquote, div[role="link"]';
const TIMESTAMP_RE = /\b\d{1,2}:\d{2}\s*(?:AM|PM)\b|·/i;

const isNested = (el, article) => {
    let node = el.parentElement;
    while (node && node !== article) {
        if (node.matches(QUOTE_CONTAINER_SELECTOR)) return true;
        node = node.parentElement;
    }
    return false;
};

const own = (article, selector) =>
    [...article.querySelectorAll(selector)].filter((el) => !isNested(el, article));

const parseStatusLink = (link) => {
    const href = link.getAttribute('href');
    if (!href) return null;
    try {
        const parts = new URL(href, location.origin).pathname.split('/').filter(Boolean);
        const validLength =
            parts.length === 3 || (parts.length === 4 && parts[3] === 'history');
        if (!validLength || parts[1] !== 'status' || !/^\d+$/.test(parts[2])) {
            return null;
        }
        return { username: parts[0], postId: parts[2] };
    } catch {
        return null;
    }
};

const isTargetLink = (link, username, postId) => {
    const parsed = parseStatusLink(link);
    return (
        Boolean(parsed) &&
        parsed.username.toLowerCase() === username.toLowerCase() &&
        parsed.postId === postId
    );
};

const findTargetPost = (username, postId) => {
    const articles = [...document.querySelectorAll('[data-testid="tweet"], article')];
    for (const article of articles) {
        const permalink = [...article.querySelectorAll('a[href]')].find(
            (link) =>
                Boolean(link.querySelector('time')) &&
                !isNested(link, article) &&
                isTargetLink(link, username, postId)
        );
        if (permalink) return { article, permalink };
    }
    // Non-edited XDS posts render their permalink without a <time> element.
    for (const article of articles) {
        if (article.getAttribute('role') === 'none') continue;
        const candidates = [...article.querySelectorAll('a[href]')].filter(
            (link) =>
                !isNested(link, article) &&
                isTargetLink(link, username, postId) &&
                !/^\s*replying\s+to\b/i.test(link.textContent || '')
        );
        const permalink =
            candidates.find((link) => TIMESTAMP_RE.test(link.textContent || '')) ||
            candidates[0];
        if (permalink) return { article, permalink };
    }
    return null;
};

const findPlayers = (article) => {
    const containers = own(
        article,
        '[data-testid="videoPlayer"], div[role="group"][aria-label="Video"]'
    );
    const topContainers = containers.filter(
        (el) => !containers.some((other) => other !== el && other.contains(el))
    );
    const standaloneVideos = own(article, 'video').filter(
        (video) => !topContainers.some((container) => container.contains(video))
    );
    return [...topContainers, ...standaloneVideos].sort((a, b) =>
        a.compareDocumentPosition(b) & Node.DOCUMENT_POSITION_FOLLOWING ? -1 : 1
    );
};

const urlPath = (value) => {
    try {
        return value ? new URL(value, location.origin).pathname : null;
    } catch {
        return null;
    }
};

const upgradeImageUrl = (raw) => {
    try {
        const parsed = new URL(raw, location.origin);
        if (parsed.protocol !== 'https:') return null;
        if (parsed.hostname === 'pbs.twimg.com' && parsed.pathname.startsWith('/media/')) {
            parsed.searchParams.set('name', 'orig');
        }
        return parsed.toString();
    } catch {
        return null;
    }
};

const readText = (node) => {
    let out = '';
    for (const child of node.childNodes) {
        if (child.nodeType === Node.TEXT_NODE) {
            out += child.nodeValue || '';
        } else if (child.nodeType === Node.ELEMENT_NODE) {
            if (child.tagName === 'IMG') {
                out += child.alt || '';
            } else if (child.tagName === 'BR') {
                out += '\n';
            } else {
                out += readText(child);
            }
        }
    }
    return out;
};

const meta = (name) =>
    document.querySelector(`meta[property="${name}"], meta[name="${name}"]`)?.content || null;

const INTERNAL_HOSTS = new Set([
    'x.com',
    'www.x.com',
    'twitter.com',
    'www.twitter.com',
    't.co'
]);

const findExternalUrls = (article) => {
    const resolveExternal = (raw) => {
        if (!raw) return null;
        try {
            const parsed = new URL(raw, location.origin);
            if (parsed.protocol !== 'https:' && parsed.protocol !== 'http:') return null;
            if (INTERNAL_HOSTS.has(parsed.hostname.toLowerCase())) return null;
            return parsed.toString();
        } catch {
            return null;
        }
    };
    const urls = [];
    const seen = new Set();
    for (const link of own(article, 'a[href]')) {
        const href = link.getAttribute('href');
        if (!href) continue;
        let url = resolveExternal(href);
        if (!url) {
            try {
                if (new URL(href, location.origin).hostname.toLowerCase() !== 't.co') {
                    continue;
                }
            } catch {
                continue;
            }
            url = resolveExternal(link.getAttribute('title')?.trim());
            if (!url) {
                const text = link.textContent?.trim() || '';
                if (/^https?:\/\//i.test(text)) {
                    url = resolveExternal(text);
                } else if (
                    /^[a-z0-9-]+(?:\.[a-z0-9-]+)+\/\S*$/i.test(text) &&
                    !text.includes('…')
                ) {
                    url = resolveExternal(`https://${text}`);
                }
            }
        }
        if (url && !seen.has(url)) {
            seen.add(url);
            urls.push(url);
        }
    }
    return urls;
};

const findQuoteUrl = (article, postId) => {
    const containers = [
        ...article.querySelectorAll('[data-testid="quoteTweet"]'),
        ...article.querySelectorAll(QUOTE_CONTAINER_SELECTOR)
    ];
    for (const container of containers) {
        const links = [...container.querySelectorAll('a[href]')]
            .map((link) => ({ link, parsed: parseStatusLink(link) }))
            .filter(({ parsed }) => parsed && parsed.postId !== postId);
        const match =
            links.find(({ link }) => Boolean(link.querySelector('time'))) ||
            links.find(({ link }) => TIMESTAMP_RE.test(link.textContent || '')) ||
            links[0];
        if (match) {
            return `https://x.com/${match.parsed.username}/status/${match.parsed.postId}`;
        }
    }
    return null;
};

const getCardShortUrls = ({ username, postId }) => {
    const target = findTargetPost(username, postId);
    if (!target) return [];
    const { article } = target;
    if (findExternalUrls(article).length > 0) return [];
    if (own(article, 'img[alt="Card image"]').length === 0) return [];
    const description = meta('og:description') || '';
    return [...new Set(description.match(/https:\/\/t\.co\/[A-Za-z0-9]+/g) || [])];
};

const waitForTarget = ({ username, postId }) =>
    Boolean(findTargetPost(username, postId));

const getPlayers = ({ username, postId }) => {
    const target = findTargetPost(username, postId);
    if (!target) return null;
    return findPlayers(target.article).map((player, index) => {
        const video = player.tagName === 'VIDEO' ? player : player.querySelector('video');
        const src = video ? video.currentSrc || video.src || '' : '';
        return {
            index,
            src: src.startsWith('https://') ? src : null,
            poster: video?.poster || null
        };
    });
};

const findPlayButton = ({ username, postId, index }) => {
    const target = findTargetPost(username, postId);
    if (!target) return null;
    const container = findPlayers(target.article)[index];
    if (!container) return null;
    const buttons = [
        ...container.querySelectorAll(
            'button[data-slot="xds-button"][aria-label="Play"], button[aria-label="Play"], [data-testid="playButton"]'
        )
    ].filter((button) => !isNested(button, target.article));
    return (
        buttons.find((button) => button.getAttribute('data-slot') === 'xds-button') ||
        buttons[0] ||
        null
    );
};

const extractPost = ({ username, postId, videoUrls }) => {
    const target = findTargetPost(username, postId);
    if (!target) return null;
    const { article, permalink } = target;

    const posters = new Set(
        own(article, 'video')
            .map((video) => urlPath(video.poster))
            .filter(Boolean)
    );
    const images = [];
    const seenImages = new Set();
    for (const image of own(article, 'img[src*="pbs.twimg.com/media/"]')) {
        const raw = image.currentSrc || image.src;
        if (posters.has(urlPath(raw))) continue;
        const upgraded = upgradeImageUrl(raw);
        if (upgraded && !seenImages.has(upgraded)) {
            seenImages.add(upgraded);
            images.push(upgraded);
        }
    }

    const captionEl =
        own(article, '[data-testid="tweetText"]')[0] ||
        own(article, 'div.whitespace-pre-wrap[dir="auto"]')[0] ||
        null;
    let caption = captionEl ? readText(captionEl).trim() || null : null;
    const extraUrls = [...findExternalUrls(article)];
    const quoteUrl = findQuoteUrl(article, postId);
    if (quoteUrl) extraUrls.push(quoteUrl);
    for (const extraUrl of extraUrls) {
        if (!caption) {
            caption = extraUrl;
        } else if (!caption.includes(extraUrl)) {
            caption = `${caption}\n${extraUrl}`;
        }
    }

    return {
        username: parseStatusLink(permalink).username,
        caption,
        image_urls: images,
        video_urls: videoUrls,
        is_video: videoUrls.some(Boolean),
        is_image: images.length > 0,
        posting_date:
            permalink.querySelector('time')?.dateTime ||
            meta('article:published_time') ||
            null
    };
};
