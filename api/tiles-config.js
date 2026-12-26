export default function handler(req, res) {
    res.setHeader('Cache-Control', 'no-store, max-age=0');
    const key = process.env.GOOGLE_3D_TILES_KEY || '';
    if (!key) {
        return res.status(200).json({ enabled: false });
    }
    const referer = String(req.headers.referer || req.headers.origin || '');
    const allowed = !referer || referer.includes('race.chatgpts.kr') || referer.includes('localhost') || referer.includes('127.0.0.1') || referer.includes('.vercel.app');
    if (!allowed) {
        return res.status(403).json({ enabled: false, error: 'Forbidden origin' });
    }
    return res.status(200).json({ enabled: true, key });
}
