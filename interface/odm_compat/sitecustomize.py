"""Proteções para o Python do ODM. O executor copia este arquivo para app/venv (a pasta que o win32env.bat
do ODM põe no PYTHONPATH), de onde o Python o carrega sozinho na partida de cada processo do ODM.

Não altera nenhum arquivo do ODM: sobrevive a atualizações dele e se desfaz apagando este arquivo."""


def _proteger_exifread():
    """O ODM lê o EXIF com exifread.process_file(details=True), que decodifica o MakerNote. Em fotos da DJI Mavic 3E
    uma etiqueta do MakerNote vem vazia e a decodificação levanta IndexError, derrubando o processamento
    inteiro na primeira etapa. Se a leitura completa falhar, repete sem o MakerNote (o EXIF e o GPS ficam)."""
    try:
        import exifread
    except Exception:  # noqa: BLE001 - sem exifread não há o que proteger
        return
    original = exifread.process_file
    if getattr(original, '_protegido', False):
        return

    def process_file(f, *args, **kwargs):
        inicio = f.tell()
        try:
            return original(f, *args, **kwargs)
        except (IndexError, KeyError, TypeError, ValueError, OverflowError):
            if not kwargs.get('details', True):
                raise
            f.seek(inicio)
            return original(f, *args, **dict(kwargs, details=False))

    process_file._protegido = True
    exifread.process_file = process_file


_proteger_exifread()
