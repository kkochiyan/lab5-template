{{- define "service.env" -}}
{{- if or .Values.env .Values.dbSecretName }}
env:
  {{- range $name, $value := .Values.env }}
  - name: {{ $name }}
    value: {{ $value | quote }}
  {{- end }}
  {{- with .Values.dbSecretName }}
  - name: DB_PASS
    valueFrom:
      secretKeyRef:
        name: {{ . | quote }}
        key: password
  {{- end }}
{{- end }}
{{- end }}
