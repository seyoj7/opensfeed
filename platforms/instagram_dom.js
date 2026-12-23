const findMedia = (value, shortcode) => {
    if (!value || typeof value !== 'object') return null;
    if (value.code === shortcode && value.user) return value;
    for (const child of Object.values(value)) {
        const found = findMedia(child, shortcode);
        if (found) return found;
    }
    return null;
};

const findMediaInScripts = (shortcode) => {
    for (const script of document.querySelectorAll('script[type="application/json"]')) {
        if (!script.textContent?.includes(shortcode)) continue;
        try {
            const media = findMedia(JSON.parse(script.textContent), shortcode);
            if (media) return media;
        } catch {
            continue;
        }
    }
    return null;
};

const meta = (name) =>
    document.querySelector(`meta[property="${name}"], meta[name="${name}"]`)?.content || null;

const isVideoItem = (item) =>
    Boolean(item.is_video || item.media_type === 2 || (item.video_versions || []).length > 0);

const pickBestVersion = (versions) => {
    const valid = (versions || []).filter((v) => v?.url?.startsWith('https://'));
    if (!valid.length) return null;
    valid.sort((a, b) => (b.width || 0) * (b.height || 0) - (a.width || 0) * (a.height || 0));
    return valid[0].url;
};

const ogUsernameForShortcode = (shortcode) => {
    const ogUrl = meta('og:url');
    if (!ogUrl) return null;
    try {
        const parts = new URL(ogUrl).pathname.split('/').filter(Boolean);
        return parts[2] === shortcode ? parts[0] : null;
    } catch {
        return null;
    }
};

const extractPost = (shortcode) => {
    const media = findMediaInScripts(shortcode);
    const article = document.querySelector('article');
    const author = article?.querySelector('header a[href^="/"]');
    const title = meta('og:title') || '';
    const caption =
        media?.caption?.text?.trim() ||
        article?.querySelector('h1')?.textContent?.trim() ||
        title.match(/ on Instagram: ["“](.*)["”]$/s)?.[1] ||
        null;

    const items = media?.carousel_media?.length
        ? media.carousel_media
        : media
          ? [media]
          : [];

    const images = items
        .filter((item) => !isVideoItem(item))
        .map((item) => pickBestVersion(item.image_versions2?.candidates))
        .filter(Boolean);

    const videoItems = items.filter(isVideoItem);
    let videos = videoItems.map((item) => pickBestVersion(item.video_versions));

    if (!videos.some(Boolean)) {
        const domVideos = [...(article?.querySelectorAll('video, video source') || [])]
            .map((video) => video.currentSrc || video.src)
            .filter((src) => src?.startsWith('https://'));
        const fallbackVideos = [...new Set(domVideos)];
        if (!fallbackVideos.length) {
            const ogVideo = meta('og:video');
            if (ogVideo?.startsWith('https://')) fallbackVideos.push(ogVideo);
        }
        if (fallbackVideos.length) videos = fallbackVideos;
    }

    const isVideo = videos.some(Boolean);

    if (!images.length && !isVideo && !items.length) {
        const domImages = [...(article?.querySelectorAll('img') || [])]
            .filter((img) => !img.closest('header') && img.naturalWidth >= 200)
            .map((img) => img.currentSrc || img.src)
            .filter((src) => src?.startsWith('https://'));
        images.push(...new Set(domImages));
        if (!images.length) {
            const ogImage = meta('og:image');
            if (ogImage?.startsWith('https://')) images.push(ogImage);
        }
    }

    const uniqueImages = [...new Set(images)];
    return {
        username:
            media?.user?.username ||
            author?.getAttribute('href')?.split('/')[1] ||
            ogUsernameForShortcode(shortcode) ||
            null,
        caption,
        image_urls: uniqueImages,
        video_urls: videos,
        is_video: isVideo,
        is_image: uniqueImages.length > 0,
        posting_date: media?.taken_at
            ? new Date(media.taken_at * 1000).toISOString()
            : article?.querySelector('time[datetime]')?.dateTime ||
              meta('article:published_time') ||
              null
    };
};
