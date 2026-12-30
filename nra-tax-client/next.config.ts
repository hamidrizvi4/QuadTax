import type { NextConfig } from "next";

// Pages load nothing from other sites and can send nothing to them. Next's own inline
// scripts need 'unsafe-inline' on pages that are built ahead of time.
const contentSecurityPolicy = [
  "default-src 'self'",
  `script-src 'self' 'unsafe-inline'${process.env.NODE_ENV === 'development' ? " 'unsafe-eval'" : ''}`,
  "style-src 'self' 'unsafe-inline'",
  "img-src 'self' data: blob:",
  "object-src 'none'",
  "base-uri 'self'",
  "form-action 'self'",
  "frame-ancestors 'none'",
].join('; ');

const nextConfig: NextConfig = {
  devIndicators: false,
  poweredByHeader: false,
  async headers() {
    return [
      {
        source: "/:path*",
        headers: [
          { key: "Content-Security-Policy", value: contentSecurityPolicy },
          { key: "X-Content-Type-Options", value: "nosniff" },
          { key: "X-Frame-Options", value: "DENY" },
          { key: "Referrer-Policy", value: "strict-origin-when-cross-origin" },
          { key: "Permissions-Policy", value: "geolocation=(), microphone=(), camera=()" },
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
