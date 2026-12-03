{{- define "ledger.fullname" -}}
{{- if contains .Chart.Name .Release.Name -}}
{{- .Release.Name | trunc 63 | trimSuffix "-" -}}
{{- else -}}
{{- printf "%s-%s" .Release.Name .Chart.Name | trunc 63 | trimSuffix "-" -}}
{{- end -}}
{{- end -}}

{{- define "ledger.labels" -}}
app.kubernetes.io/name: {{ .Chart.Name }}
app.kubernetes.io/instance: {{ .Release.Name }}
app.kubernetes.io/managed-by: {{ .Release.Service }}
helm.sh/chart: {{ printf "%s-%s" .Chart.Name .Chart.Version }}
{{- end -}}

{{- define "ledger.selector" -}}
app.kubernetes.io/name: {{ .root.Chart.Name }}
app.kubernetes.io/instance: {{ .root.Release.Name }}
app.kubernetes.io/component: {{ .component }}
{{- end -}}

{{- define "ledger.secret" -}}
{{- required "secrets.existingSecret is required: create a Secret (see values.yaml) and name it here; the chart never generates passwords" .Values.secrets.existingSecret -}}
{{- end -}}

{{- define "ledger.image" -}}
{{- $tag := required "image.tag is required: set it to an image tag, e.g. the full git commit SHA published by CI" .Values.image.tag -}}
{{- printf "%s:%s" .Values.image.repository ($tag | toString) -}}
{{- end -}}

{{- define "ledger.apiName" -}}
{{- printf "%s-api" (include "ledger.fullname" . | trunc 59 | trimSuffix "-") -}}
{{- end -}}

{{- define "ledger.postgresHost" -}}
{{- printf "%s-postgres" (include "ledger.fullname" . | trunc 54 | trimSuffix "-") -}}
{{- end -}}

{{/* Environment shared by API, worker and the migrate init container. */}}
{{- define "ledger.env" -}}
{{- if .Values.postgres.enabled }}
- name: LEDGER_DB_PASSWORD
  valueFrom:
    secretKeyRef: {name: {{ include "ledger.secret" . }}, key: postgres-password}
- name: LEDGER_DATABASE_URL
  value: {{ printf "postgresql://%s:$(LEDGER_DB_PASSWORD)@%s:5432/%s" .Values.postgres.user (include "ledger.postgresHost" .) .Values.postgres.database | quote }}
{{- else }}
- name: LEDGER_DATABASE_URL
  valueFrom:
    secretKeyRef: {name: {{ include "ledger.secret" . }}, key: database-url}
{{- end }}
{{- range $k, $v := .Values.config }}
- name: {{ $k }}
  value: {{ $v | toString | quote }}
{{- end }}
{{- with .Values.extraEnv }}
{{ toYaml . }}
{{- end }}
{{- end -}}

{{- define "ledger.migrateInit" -}}
- name: migrate
  image: {{ include "ledger.image" . }}
  imagePullPolicy: {{ .Values.image.pullPolicy }}
  # Idempotent (alembic upgrade head). Retried while the database is not yet reachable; two pods racing
  # on a fresh database make one attempt fail on a duplicate object, and its retry finds head.
  command: ["sh", "-c"]
  args:
    - |
      i=0
      until ledger-entrypoint migrate; do
        i=$((i + 1))
        if [ "$i" -ge {{ .Values.migrations.maxAttempts }} ]; then echo "migrate: giving up after $i attempts" >&2; exit 1; fi
        echo "migrate: attempt $i failed; retrying in {{ .Values.migrations.intervalSeconds }}s" >&2
        sleep {{ .Values.migrations.intervalSeconds }}
      done
  env:
    {{- include "ledger.env" . | nindent 4 }}
  securityContext:
    {{- toYaml .Values.securityContext | nindent 4 }}
  resources:
    {{- toYaml .Values.worker.resources | nindent 4 }}
  volumeMounts:
    - {name: tmp, mountPath: /tmp}
{{- end -}}
