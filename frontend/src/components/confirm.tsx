"use client";

import { createContext, use, useCallback, useRef, useState, type ReactNode } from "react";
import {
  AlertDialog,
  AlertDialogAction,
  AlertDialogCancel,
  AlertDialogContent,
  AlertDialogDescription,
  AlertDialogFooter,
  AlertDialogHeader,
  AlertDialogTitle,
} from "@/components/ui/alert-dialog";

interface Question {
  title: string;
  text: ReactNode;
  /** Says what happens, such as "Cancel all orders". */
  action: string;
  isDangerous?: boolean;
}

type Confirm = (question: Question) => Promise<boolean>;
const ConfirmContext = createContext<Confirm | null>(null);

export function useConfirm(): Confirm {
  const confirm = use(ConfirmContext);
  if (!confirm) throw new Error("ConfirmProvider is missing");
  return confirm;
}

export function ConfirmProvider({ children }: { children: ReactNode }) {
  const [question, setQuestion] = useState<Question | null>(null);
  const [isOpen, setIsOpen] = useState(false);
  const answer = useRef<(isYes: boolean) => void>(() => {});

  const confirm = useCallback<Confirm>((next) => {
    answer.current(false);
    setQuestion(next);
    setIsOpen(true);
    return new Promise((resolve) => (answer.current = resolve));
  }, []);
  const close = (isYes: boolean) => {
    answer.current(isYes);
    setIsOpen(false);
  };

  return (
    <ConfirmContext value={confirm}>
      {children}
      <AlertDialog open={isOpen} onOpenChange={(open) => !open && close(false)}>
        <AlertDialogContent className="data-[size=default]:max-w-md">
          <AlertDialogHeader>
            <AlertDialogTitle>{question?.title}</AlertDialogTitle>
            <AlertDialogDescription render={<div />}>{question?.text}</AlertDialogDescription>
          </AlertDialogHeader>
          <AlertDialogFooter>
            <AlertDialogCancel>Go back</AlertDialogCancel>
            <AlertDialogAction
              variant={question?.isDangerous ? "destructive" : "default"}
              onClick={() => close(true)}
            >
              {question?.action}
            </AlertDialogAction>
          </AlertDialogFooter>
        </AlertDialogContent>
      </AlertDialog>
    </ConfirmContext>
  );
}
