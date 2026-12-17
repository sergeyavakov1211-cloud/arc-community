"""
GraphQL-операции, извлечённые из HAR (community.arc.io).

Обновление:
  1. DevTools → Network → Fetch/XHR → /api/graphql
  2. ПКМ → Copy → Copy as cURL
  3. tools/extract_graphql.py или utils.curl.export_curl_to_python()
  4. Добавьте/обновите запись в OPERATIONS
"""
from __future__ import annotations

from typing import Any

# Константы из перехвата (май 2026)
TENANT_ID = "688b1c42d1f8bff20fcac7a4"
TENANT_SLUG = "arc"
CDP_API_KEY = __import__("os").getenv("CDP_API_KEY", "")

OPERATIONS: dict[str, dict[str, Any]] = {
    "GetTenantAuthMethods": {
        "query": """query GetTenantAuthMethods($tenantId: ID!) {
  authMethods: getTenantAuthMethods(tenantId: $tenantId) {
    id
    type
    displayTitle
    __typename
  }
}
""",
        "variables": {"tenantId": TENANT_ID},
    },
    "GetAvailableTenantAuthMethods": {
        "query": """query GetAvailableTenantAuthMethods($tenantId: ID!, $emailDomain: String!) {
  authMethods: getAvailableTenantAuthMethods(
    tenantId: $tenantId
    emailDomain: $emailDomain
  ) {
    id
    type
    displayTitle
    rank
    integrationSource {
      ... on SSOIntegration {
        id
        name
        provider
        logoutUrl
        order
        __typename
      }
      ... on TenantSocialLoginProvider {
        id
        socialProvider: provider
        protocol
        clientId
        __typename
      }
      __typename
    }
    __typename
  }
}
""",
    },
    "CheckEmail": {
        "query": """query CheckEmail($tenantId: MongoID!, $email: String!) {
  checkResultData: checkEmail(tenantId: $tenantId, email: $email) {
    block
    errorMessage
    strategy
    __typename
  }
}
""",
    },
    "CheckLVTenantUserByEmail": {
        "query": """query CheckLVTenantUserByEmail($email: String!, $tenantSlug: String!) {
  res: checkLVTenantUserByEmail(email: $email, tenantSlug: $tenantSlug) {
    approved
    approvalStatus
    __typename
  }
}
""",
    },
    "tenantUserSignIn": {
        "query": """mutation tenantUserSignIn($email: String!, $callbackURL: String!, $tenantSlug: String!, $meetupId: String, $returnTo: String, $application: PasswordlessTokenApplicationEnumInput, $userTrafficData: UserTrafficDataInput) {
  res: tenantUserSignIn(
    email: $email
    callbackURL: $callbackURL
    meetupId: $meetupId
    returnTo: $returnTo
    tenantSlug: $tenantSlug
    application: $application
    userTrafficData: $userTrafficData
  ) {
    approved
    __typename
  }
}
""",
    },
    "tenantUserSignUp": {
        "query": """mutation tenantUserSignUp($signUpInfo: TenantUserSignUpInput!, $callbackURL: String!, $returnTo: String, $tenantSlug: String!, $application: PasswordlessTokenApplicationEnumInput, $withoutEmail: Boolean, $userTrafficData: UserTrafficDataInput) {
  tenantUserSignUp(
    signUpInfo: $signUpInfo
    callbackURL: $callbackURL
    returnTo: $returnTo
    tenantSlug: $tenantSlug
    application: $application
    withoutEmail: $withoutEmail
    userTrafficData: $userTrafficData
  ) {
    approved
    __typename
  }
}
""",
    },
    "MyTenantUser": {
        "query": """query MyTenantUser($tenantId: MongoID!) {
  tenantUser: myTenantUser(tenantId: $tenantId) {
    id
    tenantId
    email
    approved
    __typename
  }
}
""",
        "variables": {"tenantId": TENANT_ID},
    },
    "TenantVideoDetail": {
        "query": """query TenantVideoDetail($tenantId: String, $tenantSlug: String, $slug: String!, $raise403: Boolean, $inClub: Boolean) {
  tenantVideo: tenantVideoBySlug(
    tenantId: $tenantId
    tenantSlug: $tenantSlug
    slug: $slug
    raise403: $raise403
  ) {
    id
    slug
    title
    videoUrl
    __typename
  }
}
""",
    },
    "GetComments": {
        "query": """query GetComments($tenantId: ID!, $recordSlug: String!, $recordType: EnumContentCommentSourceType!, $sortBy: ForumCommentsSortByOptionEnum, $skip: Int, $limit: Int) {
  comments: getCommentsByRecordSlug(
    tenantId: $tenantId
    recordSlug: $recordSlug
    recordType: $recordType
    sortBy: $sortBy
    skip: $skip
    limit: $limit
  ) {
    id
    content
    __typename
  }
}
""",
    },
    # --- Заглушки: перехватите в DevTools и вставьте полный query ---
    "createContentComment": {
        "query": """# TODO: перехватите mutation при отправке комментария
mutation createContentComment($input: CreateContentCommentInput!) {
  createContentComment(input: $input) {
    id
    __typename
  }
}
""",
        "_placeholder": True,
    },
    "voteContentComment": {
        "query": """# TODO: перехватите mutation лайка/реакции
mutation voteContentComment($commentId: ID!, $voteType: VoteTypeEnum!) {
  voteContentComment(commentId: $commentId, voteType: $voteType) {
    id
    voted
    __typename
  }
}
""",
        "_placeholder": True,
    },
    "updateMyTenantUserProfile": {
        "query": """# TODO: перехватите mutation сохранения профиля (profilesave.har не содержал Save)
mutation updateMyTenantUserProfile($tenantId: MongoID!, $input: UpdateTenantUserProfileInput!) {
  updateMyTenantUserProfile(tenantId: $tenantId, input: $input) {
    id
    __typename
  }
}
""",
        "_placeholder": True,
    },
    "verifyPasswordlessToken": {
        "query": """# TODO: если callback не выставляет cookie — перехватите на /login/callback
mutation verifyPasswordlessToken($token: String!, $callbackURL: String!) {
  verifyPasswordlessToken(token: $token, callbackURL: $callbackURL) {
    success
    __typename
  }
}
""",
        "_placeholder": True,
    },
}


def build_payload(operation_name: str, variables: dict[str, Any] | None = None) -> dict[str, Any]:
    if operation_name not in OPERATIONS:
        raise KeyError(f"Неизвестная операция: {operation_name}. Добавьте в graphql_operations.OPERATIONS")
    op = OPERATIONS[operation_name]
    merged_vars = dict(op.get("variables") or {})
    if variables:
        merged_vars.update(variables)
    return {
        "operationName": operation_name,
        "variables": merged_vars,
        "query": op["query"],
    }
