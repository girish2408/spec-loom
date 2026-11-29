// SPECLOOM_EXPORT=1 builds static files that the Python package serves itself (pip install spec-loom).
const exporting = process.env.SPECLOOM_EXPORT === "1";

async function headers() {
  return [
    {
      source: "/(.*)",
      headers: [
        { key: "X-Content-Type-Options", value: "nosniff" },
        { key: "Referrer-Policy", value: "strict-origin-when-cross-origin" },
        { key: "X-Frame-Options", value: "SAMEORIGIN" },
      ],
    },
  ];
}

/** @type {import('next').NextConfig} */
const nextConfig = {
  output: exporting ? "export" : "standalone",
  images: { unoptimized: true },
  reactStrictMode: true,
  poweredByHeader: false,
  ...(exporting ? {} : { headers }),
};

export default nextConfig;
