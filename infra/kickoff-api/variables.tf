variable "project_id" {
  type = string
}

variable "environment" {
  type    = string
  default = "verify"
  validation {
    condition     = can(regex("^[a-z][a-z0-9-]{0,11}$", var.environment)) && !endswith(var.environment, "-")
    error_message = "Use up to 12 lowercase letters, digits or hyphens."
  }
}

variable "release" {
  type    = object({ commit = string, digest = string })
  default = null
  validation {
    condition = var.release == null ? true : (
      can(regex("^[0-9a-f]{40}$", var.release.commit)) &&
      can(regex("^sha256:[0-9a-f]{64}$", var.release.digest))
    )
    error_message = "Use a full commit and immutable image digest."
  }
}

variable "public_origin" {
  type    = string
  default = null
  validation {
    condition     = var.public_origin == null ? true : can(regex("^https://[a-z0-9][a-z0-9.-]*[a-z0-9]$", var.public_origin))
    error_message = "Use the actual canonical HTTPS origin with no path or trailing slash."
  }
}

variable "agent" {
  type    = object({ subject = string, audience = string })
  default = null
  validation {
    condition = var.agent == null ? true : (
      can(regex("^[0-9]{6,30}$", var.agent.subject)) &&
      can(regex("^https://[a-z0-9.-]+[.]run[.]app$", var.agent.audience))
    )
    error_message = "Use the Agent's numeric service-account subject and canonical API audience."
  }
}

variable "secret_versions" {
  type    = map(number)
  default = {}
  validation {
    condition = alltrue([for name, version in var.secret_versions :
      contains(["DATABASE_URL", "KICKOFF_GRANT_KEY", "KICKOFF_GOOGLE_CLIENT_ID", "KICKOFF_GOOGLE_CLIENT_SECRET", "KICKOFF_DROPBOX_CLIENT_ID", "KICKOFF_DROPBOX_CLIENT_SECRET", "KICKOFF_TRELLO_CLIENT_ID", "KICKOFF_TRELLO_CLIENT_SECRET"], name)
      && version >= 1 && floor(version) == version
    ])
    error_message = "Use only reviewed runtime secret names and positive numeric versions. No migration-owner URL."
  }
}

variable "application_ready" {
  type    = bool
  default = false
}

variable "browser_access_reviewed" {
  type    = bool
  default = false
  validation {
    condition     = !var.browser_access_reviewed || (var.application_ready && var.agent != null)
    error_message = "Browser access requires reviewed app auth and configured Agent identity."
  }
}
