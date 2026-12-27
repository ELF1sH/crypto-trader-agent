"use client";

import { useQuery, useQueryClient } from "@tanstack/react-query";
import { useState, type FormEvent, type ReactNode } from "react";
import { toast } from "sonner";
import { Empty, Notice } from "@/components/bits";
import { useConfirm } from "@/components/confirm";
import { Button } from "@/components/ui/button";
import { Checkbox } from "@/components/ui/checkbox";
import {
  Dialog,
  DialogContent,
  DialogDescription,
  DialogFooter,
  DialogHeader,
  DialogTitle,
} from "@/components/ui/dialog";
import { Input } from "@/components/ui/input";
import {
  Table,
  TableBody,
  TableCell,
  TableHead,
  TableHeader,
  TableRow,
} from "@/components/ui/table";
import { usePersonalAccount } from "@/lib/accounts";
import { api, errorText, read } from "@/lib/api/client";
import { apiKeysQuery } from "@/lib/api/queries";
import type { Account, ApiKey, NewApiKey } from "@/lib/api/types";
import { useChange } from "@/lib/api/use-change";
import { formatDateTime, formatMoney } from "@/lib/format";
import { copyText } from "@/lib/ids";

export function AccountSettings({ account, isEmpty }: { account: Account; isEmpty: boolean }) {
  const { personalId, setPersonalId } = usePersonalAccount();
  const confirm = useConfirm();
  const path = { params: { path: { account_id: account.id } } };
  const isOpen = account.status === "active";

  const reset = useChange(
    account.id,
    () => read(api.POST("/api/v1/accounts/{account_id}/reset", path)),
    "Account reset",
  );
  const close = useChange(
    account.id,
    () => read(api.POST("/api/v1/accounts/{account_id}/close", path)),
    "Account closed",
  );
  const needsEmpty = "Close every position and cancel every waiting order first.";

  return (
    <div className="divide-y">
      {!isOpen && (
        <Notice>This account is closed. Its history stays, but it cannot be opened again.</Notice>
      )}
      <Setting title="Name" text="Shown everywhere in the dashboard.">
        <Rename key={account.name} account={account} />
      </Setting>
      {isOpen && (
        <>
          <Setting title="My own account" text="Orders on it need no extra confirmation.">
            <label className="flex items-center gap-2">
              <Checkbox
                checked={personalId === account.id}
                onCheckedChange={(isOn) => setPersonalId(isOn ? account.id : null)}
              />
              This is my account, in this browser
            </label>
          </Setting>
          <Setting title="Leverage" text={isEmpty ? "From 1 to 20." : needsEmpty}>
            <Leverage key={account.leverage} account={account} isEmpty={isEmpty} />
          </Setting>
        </>
      )}
      <Setting title="API keys" text="An agent uses a key to trade on this account, and no other.">
        <ApiKeys account={account} />
      </Setting>
      {isOpen && (
        <>
          <Setting
            title="Reset"
            text={
              isEmpty
                ? "Back to the starting balance. The history stays, and statistics start again."
                : needsEmpty
            }
          >
            <Button
              variant="secondary"
              disabled={!isEmpty || reset.isPending}
              onClick={async () => {
                const isSure = await confirm({
                  title: `Reset ${account.name}?`,
                  text: `The balance goes from ${formatMoney(account.balance)} back to ${formatMoney(account.starting_balance)} USDT, and statistics start again.`,
                  action: "Reset account",
                  isDangerous: true,
                });
                if (isSure) reset.mutate();
              }}
            >
              Reset account
            </Button>
          </Setting>
          <Setting
            title="Close"
            text={
              isEmpty
                ? "Stops all trading on it and revokes its keys. This cannot be undone."
                : needsEmpty
            }
          >
            <Button
              variant="destructive"
              disabled={!isEmpty || close.isPending}
              onClick={async () => {
                const isSure = await confirm({
                  title: `Close ${account.name} for good?`,
                  text: "Its API keys stop working at once, and it cannot be opened again. The history stays.",
                  action: "Close account",
                  isDangerous: true,
                });
                if (!isSure) return;
                close.mutate(undefined, {
                  onSuccess: () => personalId === account.id && setPersonalId(null),
                });
              }}
            >
              Close account
            </Button>
          </Setting>
        </>
      )}
    </div>
  );
}

function Setting({ title, text, children }: { title: string; text: string; children: ReactNode }) {
  return (
    <section className="grid gap-3 px-3 py-4 md:grid-cols-[18rem_1fr] md:gap-8">
      <div>
        <h3 className="text-sm">{title}</h3>
        <p className="text-muted-foreground mt-0.5 text-sm">{text}</p>
      </div>
      <div className="min-w-0">{children}</div>
    </section>
  );
}

function Rename({ account }: { account: Account }) {
  const [name, setName] = useState(account.name);
  const rename = useChange(
    account.id,
    (next: string) =>
      read(
        api.PATCH("/api/v1/accounts/{account_id}", {
          params: { path: { account_id: account.id } },
          body: { name: next },
        }),
      ),
    "Name changed",
  );
  const next = name.trim();
  const submit = (event: FormEvent) => {
    event.preventDefault();
    if (next && next !== account.name) rename.mutate(next);
  };
  return (
    <form onSubmit={submit} className="flex max-w-md gap-2">
      <Input
        aria-label="Account name"
        value={name}
        maxLength={100}
        autoComplete="off"
        onChange={(event) => setName(event.target.value)}
      />
      <Button
        type="submit"
        variant="secondary"
        disabled={!next || next === account.name || rename.isPending}
      >
        Change name
      </Button>
    </form>
  );
}

function Leverage({ account, isEmpty }: { account: Account; isEmpty: boolean }) {
  const [text, setText] = useState(String(account.leverage));
  const change = useChange(
    account.id,
    (leverage: number) =>
      read(
        api.PUT("/api/v1/accounts/{account_id}/leverage", {
          params: { path: { account_id: account.id } },
          body: { leverage },
        }),
      ),
    "Leverage changed",
  );
  const leverage = Number(text);
  const isValid = Number.isInteger(leverage) && leverage >= 1 && leverage <= 20;
  const submit = (event: FormEvent) => {
    event.preventDefault();
    if (isValid && leverage !== account.leverage) change.mutate(leverage);
  };
  return (
    <form onSubmit={submit} className="flex gap-2">
      <Input
        aria-label="Leverage"
        value={text}
        inputMode="numeric"
        autoComplete="off"
        aria-invalid={!isValid}
        disabled={!isEmpty}
        onChange={(event) => setText(event.target.value)}
        className="w-20"
      />
      <Button
        type="submit"
        variant="secondary"
        disabled={!isEmpty || !isValid || leverage === account.leverage || change.isPending}
      >
        Change leverage
      </Button>
    </form>
  );
}

function ApiKeys({ account }: { account: Account }) {
  const { data: apiKeys, error } = useQuery(apiKeysQuery(account.id));
  const cache = useQueryClient();
  const confirm = useConfirm();
  const [name, setName] = useState("");
  const [created, setCreated] = useState<NewApiKey | null>(null);
  const create = useChange(
    account.id,
    (keyName: string) =>
      read(
        api.POST("/api/v1/accounts/{account_id}/api-keys", {
          params: { path: { account_id: account.id } },
          body: { name: keyName },
        }),
      ),
    "API key created",
  );
  const revoke = useChange(
    account.id,
    (key: ApiKey) =>
      read(
        api.DELETE("/api/v1/accounts/{account_id}/api-keys/{key_id}", {
          params: { path: { account_id: account.id, key_id: key.id } },
        }),
      ),
    "API key revoked",
  );
  const submit = (event: FormEvent) => {
    event.preventDefault();
    if (!name.trim()) return;
    create.mutate(name.trim(), {
      onSuccess: (key) => {
        setName("");
        setCreated(key);
      },
    });
  };

  return (
    <div className="grid gap-4">
      {account.status === "active" && (
        <form onSubmit={submit} className="flex max-w-md gap-2">
          <Input
            aria-label="Name of the new key"
            placeholder="Where it will be used"
            value={name}
            maxLength={100}
            autoComplete="off"
            onChange={(event) => setName(event.target.value)}
          />
          <Button type="submit" variant="secondary" disabled={!name.trim() || create.isPending}>
            Create key
          </Button>
        </form>
      )}
      {error && !apiKeys && <Notice tone="loss">{errorText(error)}</Notice>}
      {apiKeys?.length === 0 && <Empty>No keys yet</Empty>}
      {!!apiKeys?.length && (
        <Table className="narrow">
          <TableHeader>
            <TableRow>
              <TableHead>Name</TableHead>
              <TableHead>Starts with</TableHead>
              <TableHead>Created</TableHead>
              <TableHead>Last used</TableHead>
              <TableHead />
            </TableRow>
          </TableHeader>
          <TableBody>
            {apiKeys.map((key) => (
              <TableRow key={key.id}>
                <TableCell>{key.name}</TableCell>
                <TableCell>{key.prefix}</TableCell>
                <TableCell>{formatDateTime(key.created_at)}</TableCell>
                <TableCell>
                  {key.last_used_at ? formatDateTime(key.last_used_at) : "Never"}
                </TableCell>
                <TableCell className="text-right">
                  {key.revoked_at ? (
                    <span className="text-muted-foreground">
                      Revoked {formatDateTime(key.revoked_at)}
                    </span>
                  ) : (
                    <Button
                      variant="destructive"
                      size="xs"
                      disabled={revoke.isPending}
                      onClick={async () => {
                        const isSure = await confirm({
                          title: `Revoke the key ${key.name}?`,
                          text: "Whatever uses it is disconnected at once. This cannot be undone.",
                          action: "Revoke key",
                          isDangerous: true,
                        });
                        if (isSure) revoke.mutate(key);
                      }}
                    >
                      Revoke key
                    </Button>
                  )}
                </TableCell>
              </TableRow>
            ))}
          </TableBody>
        </Table>
      )}
      <NewKey
        created={created}
        onClose={() => {
          setCreated(null);
          // The full key must not stay in memory after it has been shown.
          create.reset();
          cache.getMutationCache().clear();
        }}
      />
    </div>
  );
}

function NewKey({ created, onClose }: { created: NewApiKey | null; onClose: () => void }) {
  return (
    <Dialog open={created !== null} onOpenChange={(open) => !open && onClose()}>
      <DialogContent>
        <DialogHeader>
          <DialogTitle>Save this key now</DialogTitle>
          <DialogDescription>
            This is the only time it is shown. If it gets lost, revoke it and create another one.
          </DialogDescription>
        </DialogHeader>
        <Input
          readOnly
          aria-label="API key"
          value={created?.key ?? ""}
          onFocus={(event) => event.target.select()}
        />
        <DialogFooter>
          <Button
            variant="secondary"
            onClick={async () => {
              if (await copyText(created?.key ?? "")) toast.success("Key copied");
              else toast.error("The browser did not allow copying. Select the key and copy it.");
            }}
          >
            Copy key
          </Button>
          <Button onClick={onClose}>I have saved it</Button>
        </DialogFooter>
      </DialogContent>
    </Dialog>
  );
}
