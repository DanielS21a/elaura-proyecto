from django.db import models


class DocumentoConsentimiento(models.Model):
    fecha_emision = models.DateTimeField(auto_now_add=True)

    class Meta:
        verbose_name = 'documento de consentimiento'
        verbose_name_plural = 'documentos de consentimiento'

    def __str__(self):
        return f'Consentimiento N° {self.pk} (emitido el {self.fecha_emision:%d-%m-%Y %H:%M})'
