variable "region" {
  default = "us-west-2"
}

variable "vpc_id" {}
variable "private_subnets" {
  type = list(string)
}

variable "public_subnets" {
  type = list(string)
}

variable "ecr_image" {
  description = "ECR image URI for the isofit batch worker container"
}


variable "db_security_group_id" {
  description = "Security group of database to allow access"
}

variable "api_id" {
  description = "API Gateway ID for Lambda integration"
}

variable "api_execution_arn" {
  description = "API Gateway execution ARN for Lambda permission"
  type        = string
}

variable "cognito_authorizer_id" {
  description = "Cognito JWT authorizer ID from the api module"
  type        = string
}

variable "db_secret_arn" {}
variable "dynamodb_table_arn" {}
variable "dynamodb_table_name" {}

variable "vpc_cidr_block" {
  description = "VPC cidr for subnets to be inside of"
  type        = string
}

variable "tags" {
  description = "Additional tags to apply to all network resource"
  type        = map(string)
}

variable "isofit_user_password" {
  description = "password for isofit user"
  type        = string
}

variable "isofit_user" {
  description = "username for isofit user"
  type        = string
}

variable "db_port" {
  description = "port for postgres db"
  type        = string
}

variable "db_host_url" {
  description = "host url for postgres db"
  type        = string
}

variable "db_name" {
  description = "name of postgres db"
  type        = string
}

variable "config_bucket_name" {
  description = "S3 bucket name for isofit app code and exports"
  type        = string
}

variable "config_bucket_arn" {
  description = "S3 bucket ARN for isofit app code and exports"
  type        = string
}


variable "ecr_image_slim" {
  description = "ECR image URI for the slim isofit batch worker (Dockerfile.slim — sRTMnet mounted from S3)"
  type        = string
}

variable "isofit_data_prefix" {
  description = "Prefix in the config bucket holding large ISOFIT data, mounted at /mnt/isofit-data on slim workers"
  type        = string
  default     = "isofit-data/"
}

variable "srtmnet_file" {
  description = "sRTMnet emulator .h5, relative to isofit_data_prefix; its _aux.npz sits next to it"
  type        = string
  default     = "srtmnet/sRTMnet_v120.h5"
}

variable "lambda_build_dir" {
  description = "Directory with the zip-packaged Lambdas (scripts/build_lambda_zips.sh)"
  type        = string
}

variable "psycopg2_layer_arn" {
  description = "ARN of the shared psycopg2 Lambda layer"
  type        = string
}
