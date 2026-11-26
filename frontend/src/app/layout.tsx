import type { Metadata } from "next";
import "./globals.css";

export const metadata: Metadata = {
  title: "AI Document Intelligence System",
  description:
    "Automated invoice processing, OCR, AI structured extraction, validation, PDF/Excel cross-verification, and semantic search.",
};

export default function RootLayout({ children }: { children: React.ReactNode }) {
  return (
    <html lang="en">
      <body className="min-h-screen antialiased">{children}</body>
    </html>
  );
}
