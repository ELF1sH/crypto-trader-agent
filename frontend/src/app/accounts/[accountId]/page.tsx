import { AccountView } from "@/components/account/account-view";

interface Props {
  params: Promise<{ accountId: string }>;
  searchParams: Promise<{ tab?: string | string[] }>;
}

export default async function AccountPage({ params, searchParams }: Props) {
  const [{ accountId }, { tab }] = await Promise.all([params, searchParams]);
  return (
    <AccountView
      key={accountId}
      accountId={accountId}
      tab={typeof tab === "string" ? tab : undefined}
    />
  );
}
