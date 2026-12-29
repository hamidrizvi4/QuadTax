import type { NextConfig } from "next";

const nextConfig: NextConfig = {
  devIndicators: false,
  poweredByHeader: false,
  async headers() {
    return [
      {
        source: "/:path*",
        headers: [
          { key: "X-Content-Type-Options", value: "nosniff" },
          { key: "X-Frame-Options", value: "DENY" },
          { key: "Referrer-Policy", value: "strict-origin-when-cross-origin" },
          { key: "Permissions-Policy", value: "geolocation=(), microphone=()" },
          { key: "Strict-Transport-Security", value: "max-age=63072000; includeSubDomains" },
        ],
      },
    ];
  },
  async redirects() {
    return [
      // The old seven-step wizard.
      ...["/intake/:step*", "/processing", "/results"].map((source) => ({
        source,
        destination: "/file",
        permanent: false,
      })),
      {
        source: "/blog/why-ny-ignores-your-tax-treaty",
        destination: "/blog/new-york-and-your-tax-treaty",
        permanent: true,
      },
    ];
  },
};

export default nextConfig;
