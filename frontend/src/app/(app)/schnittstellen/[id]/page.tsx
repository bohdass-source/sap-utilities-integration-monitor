import type { Metadata } from "next";

import { InterfaceView } from "@/features/interfaces";

type Props = { params: Promise<{ id: string }> };

export const metadata: Metadata = { title: "Schnittstelle" };

export default async function Page({ params }: Props) {
  return <InterfaceView interfaceId={decodeURIComponent((await params).id)} />;
}
