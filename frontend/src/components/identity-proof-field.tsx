import { TextField } from "@/components/text-field";
import { Button } from "@/components/ui/button";
import type { IdentityProof } from "@/components/use-identity-proof";
import { useSignInMethods } from "@/components/use-sign-in-methods";
import { m } from "@/lib/paraglide/messages";

type Props = {
  proof: IdentityProof;
  idPrefix: string;
  passwordLabel: string;
  passwordIntro?: string;
};

function Alert({ text }: { text: string }) {
  return (
    <p role="alert" className="mt-2">
      {text}
    </p>
  );
}

function PasswordProof({ proof, idPrefix, passwordLabel, passwordIntro }: Props) {
  return (
    <>
      {passwordIntro !== undefined && <p className="mt-4">{passwordIntro}</p>}
      <TextField
        id={`${idPrefix}-password`}
        type="password"
        autoComplete="current-password"
        required
        label={passwordLabel}
        value={proof.entered?.kind === "password" ? proof.entered.value : ""}
        onChange={(event) => proof.enter({ kind: "password", value: event.target.value })}
      />
      {proof.refusal === "incorrect" && <Alert text={m.proof_password_incorrect()} />}
    </>
  );
}

function CodeProof({ proof, idPrefix }: Pick<Props, "proof" | "idPrefix">) {
  const { codeRequest, isCodeSent } = proof;
  return (
    <>
      <p className="mt-4">{m.proof_code_intro()}</p>
      {isCodeSent && (
        <>
          <p role="status" className="mt-2">
            {m.proof_code_sent()}
          </p>
          <TextField
            id={`${idPrefix}-code`}
            inputMode="numeric"
            autoComplete="one-time-code"
            required
            label={m.proof_code_label()}
            value={proof.entered?.kind === "code" ? proof.entered.value : ""}
            onChange={(event) => proof.enter({ kind: "code", value: event.target.value })}
          />
        </>
      )}
      {proof.refusal === "incorrect" && <Alert text={m.proof_code_incorrect()} />}
      {codeRequest.isError && <Alert text={m.accounts_failed()} />}
      <Button
        type="button"
        variant="outline"
        className="mt-2 mr-2"
        disabled={codeRequest.isPending}
        onClick={() => codeRequest.mutate()}
      >
        {isCodeSent ? m.proof_code_send_again() : m.proof_code_send()}
      </Button>
    </>
  );
}

// Asks for the proof the account can give (ADR-0070, point 1): its password, or a code sent to its
// address when it has none.
export function IdentityProofField(props: Props) {
  const methods = useSignInMethods();
  if (methods.data === undefined) {
    return methods.isError ? (
      <Alert text={m.accounts_failed()} />
    ) : (
      <p className="mt-4">{m.accounts_loading()}</p>
    );
  }
  const hasPassword = methods.data.some((method) => method.kind === "password");
  return (
    <>
      {hasPassword ? (
        <PasswordProof {...props} />
      ) : (
        <CodeProof proof={props.proof} idPrefix={props.idPrefix} />
      )}
      {props.proof.refusal === "too_many" && <Alert text={m.proof_too_many()} />}
    </>
  );
}
