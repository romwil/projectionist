import { Link } from "react-router-dom";
import BackLink from "./BackLink";
import { useAuthGate } from "./UserMenu";
import { ROUTES } from "../lib/backNav.js";

/** The way back from Privacy and About: to chat for members, to sign-in for visitors. */
export default function PublicPageBack({ testId }: { testId: string }) {
  const { authReady, authenticated, multiUserEnabled } = useAuthGate({ redirect: false });
  if (authReady && multiUserEnabled && !authenticated) {
    return (
      <Link to="/login" className="title-detail-back" data-testid={testId}>
        Sign in
      </Link>
    );
  }
  return <BackLink fallbackTo={ROUTES.chat} testId={testId} label="Back to chat" />;
}
