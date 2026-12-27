"use client";

import { useRouter } from "next/navigation";
import { useState, type FormEvent } from "react";
import { Notice } from "@/components/bits";
import { Button } from "@/components/ui/button";
import { Checkbox } from "@/components/ui/checkbox";
import {
  Dialog,
  DialogContent,
  DialogDescription,
  DialogFooter,
  DialogHeader,
  DialogTitle,
  DialogTrigger,
} from "@/components/ui/dialog";
import { Input } from "@/components/ui/input";
import { Label } from "@/components/ui/label";
import { usePersonalAccount } from "@/lib/accounts";
import { api, errorText, read } from "@/lib/api/client";
import { useChange } from "@/lib/api/use-change";
import { parseAmount } from "@/lib/decimal";

export function CreateAccount() {
  const router = useRouter();
  const { personalId, setPersonalId } = usePersonalAccount();
  const [isOpen, setIsOpen] = useState(false);
  const [name, setName] = useState("");
  const [balance, setBalance] = useState("10000");
  const [isMine, setIsMine] = useState(false);

  const amount = parseAmount(balance);
  const problem = !name.trim()
    ? "Enter a name."
    : !amount || amount.isZero()
      ? "Enter a starting balance above zero."
      : null;
  const [wasTried, setWasTried] = useState(false);

  const create = useChange(
    null,
    () =>
      read(
        api.POST("/api/v1/accounts", {
          body: { name: name.trim(), starting_balance: amount!.toFixed() },
        }),
      ),
    "Account created",
  );
  const submit = (event: FormEvent) => {
    event.preventDefault();
    setWasTried(true);
    if (problem) return;
    create.mutate(undefined, {
      onSuccess: (account) => {
        if (isMine) setPersonalId(account.id);
        setIsOpen(false);
        router.push(isMine ? `/trade/${account.id}` : `/accounts/${account.id}?tab=settings`);
      },
    });
  };

  return (
    <Dialog
      open={isOpen}
      onOpenChange={(open) => {
        setIsOpen(open);
        if (!open) return;
        setName("");
        setWasTried(false);
        setIsMine(personalId === null);
        create.reset();
      }}
    >
      <DialogTrigger render={<Button />}>Create account</DialogTrigger>
      <DialogContent>
        <form onSubmit={submit} noValidate className="grid gap-4">
          <DialogHeader>
            <DialogTitle>Create account</DialogTitle>
            <DialogDescription>
              For yourself, or for one agent. To compare accounts fairly, start them with the same
              balance.
            </DialogDescription>
          </DialogHeader>
          <div className="grid gap-1.5">
            <Label htmlFor="account-name">Name</Label>
            <Input
              id="account-name"
              value={name}
              maxLength={100}
              autoComplete="off"
              onChange={(event) => setName(event.target.value)}
            />
          </div>
          <div className="grid gap-1.5">
            <Label htmlFor="account-balance">Starting balance, USDT</Label>
            <Input
              id="account-balance"
              value={balance}
              inputMode="decimal"
              autoComplete="off"
              onChange={(event) => setBalance(event.target.value)}
            />
          </div>
          <Label className="items-start font-normal">
            <Checkbox checked={isMine} onCheckedChange={(isOn) => setIsMine(isOn)} />
            <span>
              This is my own account. Orders on it need no extra confirmation. Only this browser
              remembers the choice.
            </span>
          </Label>
          {wasTried && problem && <Notice tone="loss">{problem}</Notice>}
          {create.error && <Notice tone="loss">{errorText(create.error)}</Notice>}
          <DialogFooter>
            <Button type="submit" disabled={create.isPending}>
              Create account
            </Button>
          </DialogFooter>
        </form>
      </DialogContent>
    </Dialog>
  );
}
