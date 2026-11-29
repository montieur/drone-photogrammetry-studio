<div align="center">

<img src="interface/web/logo.png" alt="Drone Photogrammetry Studio" height="60">

# Drone Photogrammetry Studio

**Interface web passo a passo, nativa no Windows, para o [OpenDroneMap](https://github.com/OpenDroneMap/ODM) — pontos de controle, RTK, nitidez das bordas do ortomosaico e relatório de precisão pelas normas brasileiras (ET-CQDG / PEC-PCD).**

[![tests](https://github.com/montieur/drone-photogrammetry-studio/actions/workflows/tests.yml/badge.svg)](https://github.com/montieur/drone-photogrammetry-studio/actions/workflows/tests.yml)
![Licença](https://img.shields.io/badge/licen%C3%A7a-MIT-029cfe)
![Windows](https://img.shields.io/badge/Windows-10%20%7C%2011-6cd8b6)

<img src="docs/img/capa.jpg" alt="Nuvem de pontos densa de um levantamento urbano" width="100%">

</div>

[English README](README.md) · [Manual completo em português](docs/MANUAL.pt-BR.md) · [Arquitetura](docs/ARCHITECTURE.md) · [Notas de engenharia](docs/ENGINEERING-NOTES.md)

## O que é

O ODM é um ótimo motor de fotogrametria, mas é usado por linha de comando ou por uma interface que depende de Docker. Este projeto roda o **ODM nativo do Windows**
(sem Docker, sem WSL, sem máquina virtual) por trás de um aplicativo web local que conduz o levantamento inteiro: fotos → pontos de controle → processamento →
ortomosaico, MDS, MDT e nuvem de pontos → relatório de precisão. Ele corrige problemas reais de projetos: alinhamento lento, bordas de telhado "derretidas",
MDT que ainda tem quarteirões inteiros e relatórios de precisão que não seguem as normas cartográficas brasileiras.

## Destaques

- **Fluxo em 6 passos:** projeto → fotos e área de interesse → pontos de controle → parâmetros → processamento → resultados.
- **Pontos de controle** em vários formatos, com previsão de onde o alvo aparece em cada foto e visor de marcação com cruzeta e minilupa.
- **RTK:** lê o status e a precisão de cada foto DJI, ajusta RTK e pontos de controle juntos e entrega os produtos em SIRGAS 2000 / UTM.
- **Nitidez das bordas do ortomosaico:** planeja a malha 2,5D e a resolução da nuvem pelo voo, para telhados sem "derretimento".
- **MDT sem edificações:** filtro de simulação de tecido (CSF) por tipo de terreno.
- **Precisão posicional (PEC-PCD):** pontos de checagem triangulados a partir das câmeras ajustadas, com classe por escala, teste de tendência e detecção de pontos anômalos.
- **Processamento independente:** fechar o navegador não interrompe; cancelar, retomar de uma etapa e estimativa de tempo que aprende com a máquina.
- **Projetos em qualquer disco:** criar, mover e localizar sem perder a referência.
- **Instalador** por usuário que baixa e confere o ODM (SHA-256 e assinatura).

As histórias de engenharia por trás disso — com as medições — estão em [`docs/ENGINEERING-NOTES.md`](docs/ENGINEERING-NOTES.md) (em inglês).

## Instalar

Ainda não há versão publicada: gere o instalador com o Inno Setup 6 (`setup\compilar_setup.bat`) ou rode direto do código. Mínimo: Windows 10/11 de 64 bits, 16 GB de RAM e 30 a 100 GB de disco por voo; placa NVIDIA é opcional. Detalhes no [manual](docs/MANUAL.pt-BR.md#instalação).

## Testes

```powershell
python -W error::ResourceWarning -m unittest discover -s tests -v
```

90 testes com dados sintéticos, rodando na integração contínua do GitHub (Windows) a cada envio.

## Licença

MIT (veja [`LICENSE`](LICENSE)). O OpenDroneMap (AGPL-3.0) é um programa separado, instalado à parte. Desenvolvido por [montieur](https://github.com/montieur) a partir de trabalho real de levantamento no Brasil.
