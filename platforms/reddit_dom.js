const DELETED_VALUES = new Set(["", "[deleted]", "[removed]"]);
const IMAGE_EXT_RE = /\.(?:jpg|jpeg|png|webp|gif)$/i;

const cleanText = (value) => {
  if (typeof value !== "string") return null;
  const trimmed = value.trim();
  return trimmed && !DELETED_VALUES.has(trimmed) ? trimmed : null;
};

const toHttps = (raw) => {
  if (typeof raw !== "string" || !raw) return null;
  try {
    const parsed = new URL(raw, location.origin);
    if (parsed.protocol === "http:" && parsed.hostname.endsWith("redd.it")) {
      parsed.protocol = "https:";
    }
    return parsed.protocol === "https:" ? parsed.toString() : null;
  } catch {
    return null;
  }
};

const parseIntAttr = (value) => {
  const num = Number.parseInt(value || "0", 10);
  return Number.isFinite(num) ? num : 0;
};

const parseTimestamp = (raw) => {
  if (!raw) return null;
  const ms = Date.parse(raw);
  return Number.isNaN(ms) ? raw : new Date(ms).toISOString();
};

const extractImages = (post) => {
  const images = [];
  const seen = new Set();
  const add = (raw) => {
    const url = toHttps(raw);
    if (url && !seen.has(url)) {
      seen.add(url);
      images.push(url);
    }
  };

  // Gallery carousel images
  const galleryImgs = post.querySelectorAll(
    "gallery-carousel img, faceplate-carousel img",
  );
  for (const img of galleryImgs) {
    const src = img.getAttribute("data-lazy-src") || img.currentSrc || img.src;
    if (src && (src.includes("i.redd.it") || src.includes("preview.redd.it"))) {
      add(src);
    }
  }
  if (images.length) return images;

  // Single image / post-media container
  const contentHref = post.getAttribute("content-href");
  if (contentHref) {
    try {
      const parsed = new URL(contentHref, location.origin);
      if (
        IMAGE_EXT_RE.test(parsed.pathname) ||
        parsed.hostname === "i.redd.it"
      ) {
        add(contentHref);
        if (images.length) return images;
      }
    } catch {
      // ignore invalid URL
    }
  }

  const postType = (post.getAttribute("post-type") || "").toLowerCase();
  if (postType === "image" || postType === "gallery") {
    const mediaImgs = post.querySelectorAll(
      '[slot="post-media-container"] img, shreddit-aspect-ratio img, img.media-element',
    );
    for (const img of mediaImgs) {
      const src =
        img.getAttribute("data-lazy-src") || img.currentSrc || img.src;
      if (src && !src.includes("external-preview")) {
        add(src);
      }
    }
  }
  return images;
};

const extractVideo = (post) => {
  const player = post.querySelector("shreddit-player, shreddit-player-2");
  const srcAttr = toHttps(player?.getAttribute("src"));
  if (srcAttr && srcAttr.includes(".m3u8")) {
    return { url: srcAttr, isGif: Boolean(player?.hasAttribute("gif")) };
  }

  const packaged = player?.getAttribute("packaged-media-json");
  if (packaged) {
    try {
      const parsed = JSON.parse(packaged);
      const playlistUrl = toHttps(
        parsed?.playbackMp4s?.permutations?.[0]?.source?.url,
      );
      if (playlistUrl) {
        return { url: playlistUrl, isGif: Boolean(player?.hasAttribute("gif")) };
      }
    } catch {
      // fall through
    }
  }

  if (srcAttr) {
    return { url: srcAttr, isGif: Boolean(player?.hasAttribute("gif")) };
  }

  const video = post.querySelector("video");
  const source = video?.querySelector("source");
  const videoUrl = toHttps(
    source?.getAttribute("src") || video?.getAttribute("src") || video?.currentSrc,
  );
  if (videoUrl) {
    return { url: videoUrl, isGif: Boolean(player?.hasAttribute("gif")) };
  }

  return null;
};

const extractComments = () => {
  const comments = [];
  const els = document.querySelectorAll('shreddit-comment[depth="0"]');
  for (const el of els) {
    if (el.hasAttribute("is-deleted") || el.hasAttribute("is-removed")) {
      continue;
    }
    const author = cleanText(el.getAttribute("author"));
    const bodyEl = el.querySelector('[slot="comment"]');
    const text = cleanText(bodyEl?.textContent || "");
    if (!author || !text) continue;
    comments.push({
      author,
      text,
      score: parseIntAttr(el.getAttribute("score")),
    });
    if (comments.length >= 20) break;
  }
  return comments;
};

const extractPost = () => {
  const post = document.querySelector("shreddit-post");
  if (!post) return null;

  const title = cleanText(post.getAttribute("post-title"));
  const bodyEl = post.querySelector('[slot="text-body"]');
  const body = cleanText(bodyEl?.textContent || "");
  const subredditRaw =
    post.getAttribute("subreddit-name") ||
    post.getAttribute("subreddit-prefixed-name") ||
    "";
  const subreddit = subredditRaw.replace(/^r\//, "").trim() || null;
  const author = cleanText(post.getAttribute("author"));
  const score = parseIntAttr(post.getAttribute("score"));
  const postingDate = parseTimestamp(post.getAttribute("created-timestamp"));
  const imageUrls = extractImages(post);
  const videoInfo = extractVideo(post);
  const videoUrls = videoInfo ? [videoInfo.url] : [];

  return {
    post: {
      title,
      body,
      subreddit,
      author,
      score,
      posting_date: postingDate,
      image_urls: imageUrls,
      video_urls: videoUrls,
      is_video: videoUrls.length > 0,
      is_image: imageUrls.length > 0,
      comments: extractComments(),
    },
    video_is_gif: videoInfo ? videoInfo.isGif : false,
  };
};
