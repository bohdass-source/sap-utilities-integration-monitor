import type { Metadata, Viewport } from "next";
import { GeistMono } from "geist/font/mono";
import { GeistSans } from "geist/font/sans";

import "./globals.css";

export const metadata: Metadata = {
  title: { default: "Integrationsmonitor", template: "%s · Integrationsmonitor" },
  description:
    "Überwachung von Marktprozessen in der Versorgungswirtschaft. Unabhängiges Portfolioprojekt mit fiktiven Daten.",
  robots: { index: false, follow: false },
};

export const viewport: Viewport = { width: "device-width", initialScale: 1 };

export default function RootLayout({ children }: { children: React.ReactNode }) {
  return (
    <html lang="de" className={`${GeistSans.variable} ${GeistMono.variable}`}>
      <body className="min-h-dvh font-sans text-sm antialiased">{children}</body>
    </html>
  );
}
