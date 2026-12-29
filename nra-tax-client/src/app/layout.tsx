import type { Metadata, Viewport } from "next";
import { Mona_Sans } from "next/font/google";

import "./globals.css";

const mona = Mona_Sans({ variable: "--font-mona", subsets: ["latin", "latin-ext"], axes: ["wdth"] });

const description =
  "Upload your W-2, I-94 and passport. QuadTax reads them, applies your tax treaty and fills in your nonresident US tax return, ready to sign and mail.";

export const metadata: Metadata = {
  title: {
    default: "QuadTax: US tax returns for international students and scholars",
    template: "%s | QuadTax",
  },
  description,
  openGraph: { title: "QuadTax: US tax returns for international students and scholars", description, type: "website" },
};

export const viewport: Viewport = { themeColor: "#ffffff" };

export default function RootLayout({ children }: Readonly<{ children: React.ReactNode }>) {
  return (
    <html lang="en" className={`${mona.variable} antialiased`}>
      <body>{children}</body>
    </html>
  );
}
