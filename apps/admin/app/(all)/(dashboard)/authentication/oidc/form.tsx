/**
 * Copyright (c) 2026-present HobOps and contributors
 * SPDX-License-Identifier: AGPL-3.0-only
 * See the LICENSE file for details.
 */

import { isEmpty } from "lodash-es";
// plane internal packages
import { API_BASE_URL } from "@plane/constants";
import type { IFormattedInstanceConfiguration, TInstanceOIDCAuthenticationConfigurationKeys } from "@plane/types";
// components
import { CodeBlock } from "@/components/common/code-block";
import type { TControllerInputFormField } from "@/components/common/controller-input";
import type { TControllerSwitchFormField } from "@/components/common/controller-switch";
import type { TCopyField } from "@/components/common/copy-field";
import { OAuthProviderForm } from "@/components/authentication/oauth-provider-form";
// hooks
import { useOAuthProviderConfigForm } from "@/hooks/use-oauth-provider-config-form";

type Props = {
  config: IFormattedInstanceConfiguration;
};

type OIDCConfigFormValues = Record<TInstanceOIDCAuthenticationConfigurationKeys, string>;

const OIDC_FORM_SWITCH_FIELD: TControllerSwitchFormField<OIDCConfigFormValues> = {
  name: "ENABLE_OIDC_SYNC",
  label: "OpenID Connect",
};

export function InstanceOIDCConfigForm(props: Props) {
  const { config } = props;
  // form data
  const {
    control,
    formState: { errors },
    onSave,
  } = useOAuthProviderConfigForm<OIDCConfigFormValues>("OpenID Connect", {
    OIDC_PROVIDER_NAME: config["OIDC_PROVIDER_NAME"] || "SSO",
    OIDC_ISSUER: config["OIDC_ISSUER"],
    OIDC_CLIENT_ID: config["OIDC_CLIENT_ID"],
    OIDC_CLIENT_SECRET: config["OIDC_CLIENT_SECRET"],
    OIDC_SCOPES: config["OIDC_SCOPES"] || "openid email profile",
    ENABLE_OIDC_SYNC: config["ENABLE_OIDC_SYNC"] || "0",
  });

  const originURL = !isEmpty(API_BASE_URL) ? API_BASE_URL : typeof window !== "undefined" ? window.location.origin : "";

  const OIDC_FORM_FIELDS: TControllerInputFormField<OIDCConfigFormValues>[] = [
    {
      key: "OIDC_PROVIDER_NAME",
      type: "text",
      label: "Button label",
      description: <>Shown on the login page as &quot;Continue with …&quot;.</>,
      placeholder: "SSO",
      error: Boolean(errors.OIDC_PROVIDER_NAME),
      required: true,
    },
    {
      key: "OIDC_ISSUER",
      type: "text",
      label: "Issuer URL",
      description: (
        <>
          The provider&apos;s issuer. Plane reads <CodeBlock darkerShade>/.well-known/openid-configuration</CodeBlock>{" "}
          under it. In Authentik: <CodeBlock darkerShade>https://sso.example.com/application/o/plane/</CodeBlock>.
        </>
      ),
      placeholder: "https://sso.example.com/application/o/plane/",
      error: Boolean(errors.OIDC_ISSUER),
      required: true,
    },
    {
      key: "OIDC_CLIENT_ID",
      type: "text",
      label: "Client ID",
      description: <>From the OAuth2/OpenID provider (confidential client) in your identity provider.</>,
      placeholder: "plane",
      error: Boolean(errors.OIDC_CLIENT_ID),
      required: true,
    },
    {
      key: "OIDC_CLIENT_SECRET",
      type: "password",
      label: "Client secret",
      description: <>From the same provider.</>,
      placeholder: "",
      error: Boolean(errors.OIDC_CLIENT_SECRET),
      required: true,
    },
    {
      key: "OIDC_SCOPES",
      type: "text",
      label: "Scopes",
      description: <>Space-separated. Must include openid and email.</>,
      placeholder: "openid email profile",
      error: Boolean(errors.OIDC_SCOPES),
      required: false,
    },
  ];

  const OIDC_SERVICE_FIELD: TCopyField[] = [
    {
      key: "Callback_URI",
      label: "Redirect URI",
      url: `${originURL}/auth/oidc/callback/`,
      description: (
        <>
          We will auto-generate this. Add it to the <CodeBlock darkerShade>Redirect URIs</CodeBlock> of the provider in
          your identity provider.
        </>
      ),
    },
  ];

  return (
    <OAuthProviderForm
      providerName="OpenID Connect"
      control={control}
      formFields={OIDC_FORM_FIELDS}
      switchField={OIDC_FORM_SWITCH_FIELD}
      onSave={onSave}
      serviceDetails={OIDC_SERVICE_FIELD}
    />
  );
}
