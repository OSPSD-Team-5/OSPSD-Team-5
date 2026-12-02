variable "project_id" {
  type        = string
  description = "Existing Team 5 GCP project; no credentials belong in Terraform."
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
  type = object({
    commit = string
    digest = string
  })
  default     = null
  description = "Null creates foundations only. A reviewed agent image must exist before setting this."
  validation {
    condition = var.release == null ? true : (
      can(regex("^[0-9a-f]{40}$", var.release.commit)) &&
      can(regex("^sha256:[0-9a-f]{64}$", var.release.digest))
    )
    error_message = "Provide a full commit SHA and immutable sha256 image digest."
  }
}

variable "api" {
  type = object({
    service_name = string
    service_url  = string
    audience     = string
  })
  default     = null
  description = "Verified M2 API in this project/region, not the shared-account M1 API."
  validation {
    condition = var.api == null ? true : (
      can(regex("^[a-z][a-z0-9-]{0,61}[a-z0-9]$", var.api.service_name)) &&
      can(regex("^https://[a-z0-9.-]+[.]run[.]app$", var.api.service_url)) &&
      var.api.audience == var.api.service_url
    )
    error_message = "Use the canonical HTTPS Cloud Run URL as base URL and audience."
  }
}

variable "application_ready" {
  type        = bool
  default     = false
  description = "Operator assertion: real entrypoint, health, session/run authorization and image smoke have been reviewed."
}

variable "browser_access_reviewed" {
  type        = bool
  default     = false
  description = "After reviewed application auth, permit Firebase/browser traffic. IAM stays enabled by default."
  validation {
    condition     = !var.browser_access_reviewed || var.application_ready
    error_message = "Review application session/run/CSRF checks before enabling browser access."
  }
}

variable "execution_paused" {
  type        = bool
  default     = false
  description = "Pause admission to Agent draft and publish endpoints while reads remain available."
}

variable "model" {
  type = object({
    backend = optional(string, "scripted")
    name    = optional(string)
    api_key = optional(object({
      secret_id = string
      version   = number
    }))
  })
  default     = {}
  description = "Model configuration, never secret values. Scripted probes require no key."
  validation {
    condition = (
      can(regex("^[a-z][a-z0-9_-]*$", var.model.backend)) &&
      (var.model.backend == "scripted" ? var.model.api_key == null : try(length(trimspace(var.model.name)) > 0, false)) &&
      (var.model.api_key == null ? true : (
        can(regex("^[A-Za-z0-9_-]+$", var.model.api_key.secret_id)) &&
        var.model.api_key.version >= 1 && floor(var.model.api_key.version) == var.model.api_key.version
      ))
    )
    error_message = "Scripted uses no key; other backends need a model name and any key reference must pin a numeric version."
  }
}
