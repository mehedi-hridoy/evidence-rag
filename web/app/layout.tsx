import type { Metadata } from "next";
import localFont from "next/font/local";
import { Providers } from "@/components/providers";
import "./globals.css";

// Self-hosted (next/font/local): the build and the running app make no Google Fonts request.
// Files, sources and licences: app/fonts/README.md.
const geistSans = localFont({
  src: "./fonts/Geist-Variable.woff2",
  variable: "--font-geist-sans",
  weight: "100 900",
});
const geistMono = localFont({
  src: "./fonts/GeistMono-Variable.woff2",
  variable: "--font-geist-mono",
  preload: false,
  weight: "100 900",
});
// Bengali glyphs only (weights 400 and 600). preload off, and unicode-range limits the face to
// Bengali code points, so English sessions never download it.
const notoBengali = localFont({
  src: [
    { path: "./fonts/NotoSansBengali-400.woff2", weight: "400", style: "normal" },
    { path: "./fonts/NotoSansBengali-600.woff2", weight: "600", style: "normal" },
  ],
  variable: "--font-noto-bengali",
  preload: false,
  declarations: [{ prop: "unicode-range", value: "U+0964-0965,U+0980-09FF,U+200C-200D,U+25CC" }],
});

export const metadata: Metadata = {
  title: "EvidenceRAG",
  description: "Ask your documents and check every answer against the passage it came from.",
};

export default function RootLayout({ children }: LayoutProps<"/">) {
  return (
    <html
      lang="en"
      className={`${geistSans.variable} ${geistMono.variable} ${notoBengali.variable} h-full antialiased`}
    >
      <body className="min-h-full flex flex-col">
        <Providers>{children}</Providers>
      </body>
    </html>
  );
}
