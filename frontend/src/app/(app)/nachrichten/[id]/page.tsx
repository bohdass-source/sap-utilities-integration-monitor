import type { Metadata } from "next";

import { MessageView } from "@/features/message-view";

type Props = { params: Promise<{ id: string }> };

export const metadata: Metadata = { title: "Nachricht" };

export default async function Page({ params }: Props) {
  return <MessageView messageId={decodeURIComponent((await params).id)} />;
}
