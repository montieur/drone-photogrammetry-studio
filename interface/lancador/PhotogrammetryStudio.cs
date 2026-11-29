// Lançador da Interface Drone Photogrammetry Studio.
// Inicia o servidor local (sem janela preta), abre o navegador e fica na bandeja do Windows.
// Compilar: ver compilar.bat nesta pasta (C# 5 / .NET Framework 4).
using System;
using System.Collections.Generic;
using System.Diagnostics;
using System.Drawing;
using System.IO;
using System.Net;
using System.Reflection;
using System.Threading;
using System.Web.Script.Serialization;
using System.Windows.Forms;

[assembly: AssemblyTitle("Drone Photogrammetry Studio")]
[assembly: AssemblyProduct("Drone Photogrammetry Studio")]
[assembly: AssemblyCompany("montieur")]
[assembly: AssemblyVersion("1.3.0.0")]
[assembly: AssemblyFileVersion("1.3.0.0")]
[assembly: AssemblyInformationalVersion("1.3.0")]

static class Programa
{
    const string Url = "http://127.0.0.1:8765/";
    static string pastaOdm;
    static Process servidor;
    static NotifyIcon icone;
    static StreamWriter log;
    static System.Windows.Forms.Timer vigia;
    static Dictionary<string, string> ultimosEstados;

    [STAThread]
    static void Main()
    {
        pastaOdm = Path.GetDirectoryName(Application.ExecutablePath);
        bool primeiro;
        using (var mutex = new Mutex(true, "Drone_Photogrammetry_Studio", out primeiro))
        {
            if (!primeiro || ServidorRespondendo())
            {
                AbrirNavegador();
                return;
            }
            Application.EnableVisualStyles();
            if (!GarantirOdm()) return;
            if (!IniciarServidor()) return;
            CriarIcone();
            string ativo = VerificarProcessamentos();
            icone.ShowBalloonTip(4000, "Drone Photogrammetry Studio",
                ativo != null ? "Processamento em andamento — " + ativo : "Interface aberta no navegador. Para encerrar, use este ícone perto do relógio.",
                ToolTipIcon.Info);
            vigia = new System.Windows.Forms.Timer { Interval = 10000 };
            vigia.Tick += (s, e) => VerificarProcessamentos();
            vigia.Start();
            AbrirNavegador();
            Application.Run();
        }
    }

    // Pasta dos projetos: a do config.json (escolhida na instalação) ou "projetos" ao lado do programa.
    static string PastaProjetos()
    {
        try
        {
            string cfg = Path.Combine(pastaOdm, "config.json");
            if (File.Exists(cfg))
            {
                var d = (Dictionary<string, object>)new JavaScriptSerializer().DeserializeObject(File.ReadAllText(cfg));
                object v;
                if (d.TryGetValue("pasta_projetos", out v) && v != null && Convert.ToString(v) != "")
                    return Environment.ExpandEnvironmentVariables(Convert.ToString(v));
            }
        }
        catch { }
        return Path.Combine(pastaOdm, "projetos");
    }

    // Primeira abertura: sem o OpenDroneMap em .\app, oferece instalar (instalar_odm.ps1, com conferência de hash e assinatura).
    static bool GarantirOdm()
    {
        if (File.Exists(Path.Combine(pastaOdm, "app", "run.bat"))) return true;
        string script = Path.Combine(pastaOdm, "instalar_odm.ps1");
        if (!File.Exists(script))
        {
            MessageBox.Show("O OpenDroneMap não está instalado e o instalador (instalar_odm.ps1) não foi encontrado.\nReinstale o Drone Photogrammetry Studio.",
                            "Drone Photogrammetry Studio", MessageBoxButtons.OK, MessageBoxIcon.Error);
            return false;
        }
        var r = MessageBox.Show(
            "Falta instalar o OpenDroneMap, o motor que processa as fotos.\n\n" +
            "• Download: cerca de 234 MB, do GitHub oficial do OpenDroneMap\n" +
            "• O Windows vai pedir permissão de administrador\n" +
            "• Leva alguns minutos; uma janela mostra o andamento\n\n" +
            "Instalar agora?",
            "Drone Photogrammetry Studio — primeira configuração", MessageBoxButtons.YesNo, MessageBoxIcon.Information);
        if (r != DialogResult.Yes) return false;
        var psi = new ProcessStartInfo(Path.Combine(Environment.SystemDirectory, @"WindowsPowerShell\v1.0\powershell.exe"),
                                       "-NoProfile -ExecutionPolicy Bypass -File \"" + script + "\" -Pausar");
        psi.UseShellExecute = false;
        psi.WorkingDirectory = pastaOdm;
        using (var p = Process.Start(psi)) p.WaitForExit();
        if (File.Exists(Path.Combine(pastaOdm, "app", "run.bat"))) return true;
        MessageBox.Show("O OpenDroneMap não foi instalado. Abra o programa de novo para tentar outra vez.",
                        "Drone Photogrammetry Studio", MessageBoxButtons.OK, MessageBoxIcon.Warning);
        return false;
    }

    static bool IniciarServidor()
    {
        string bat = Path.Combine(pastaOdm, "Abrir Interface.bat");
        if (!File.Exists(bat))
        {
            MessageBox.Show("Não encontrei:\n" + bat + "\n\nO programa precisa ficar na pasta ODM.", "Drone Photogrammetry Studio", MessageBoxButtons.OK, MessageBoxIcon.Error);
            return false;
        }
        string caminhoLog = Path.Combine(pastaOdm, "interface", "servidor.log");
        log = new StreamWriter(caminhoLog, false) { AutoFlush = true };
        var psi = new ProcessStartInfo(Environment.GetEnvironmentVariable("ComSpec") ?? "cmd.exe",
                                       "/c \"\"" + bat + "\" --sem-navegador\"");
        psi.WorkingDirectory = pastaOdm;
        psi.UseShellExecute = false;
        psi.CreateNoWindow = true;
        psi.RedirectStandardInput = true;
        psi.RedirectStandardOutput = true;
        psi.RedirectStandardError = true;
        servidor = new Process { StartInfo = psi, EnableRaisingEvents = true };
        servidor.OutputDataReceived += (s, e) => { if (e.Data != null) lock (log) log.WriteLine(e.Data); };
        servidor.ErrorDataReceived += (s, e) => { if (e.Data != null) lock (log) log.WriteLine(e.Data); };
        servidor.Start();
        servidor.StandardInput.Close(); // o "pause" do .bat termina sozinho
        servidor.BeginOutputReadLine();
        servidor.BeginErrorReadLine();

        var limite = DateTime.Now.AddSeconds(40);
        while (DateTime.Now < limite)
        {
            if (servidor.HasExited) break;
            if (ServidorRespondendo())
            {
                servidor.Exited += (s, e) => ServidorCaiu();
                return true;
            }
            Thread.Sleep(500);
        }
        Encerrar(false);
        MessageBox.Show("A interface não conseguiu iniciar.\nVeja o registro em:\n" + caminhoLog, "Drone Photogrammetry Studio", MessageBoxButtons.OK, MessageBoxIcon.Error);
        return false;
    }

    static void CriarIcone()
    {
        var menu = new ContextMenuStrip();
        menu.Items.Add("Abrir interface", null, (s, e) => AbrirNavegador()).Font = new Font(menu.Font, FontStyle.Bold);
        menu.Items.Add("Abrir pasta de projetos", null, (s, e) => Process.Start("explorer.exe", "\"" + PastaProjetos() + "\""));
        menu.Items.Add(new ToolStripSeparator());
        menu.Items.Add("Sair", null, (s, e) => Sair());
        icone = new NotifyIcon
        {
            Icon = Icon.ExtractAssociatedIcon(Application.ExecutablePath),
            Text = "Drone Photogrammetry Studio",
            ContextMenuStrip = menu,
            Visible = true,
        };
        icone.DoubleClick += (s, e) => AbrirNavegador();
        icone.BalloonTipClicked += (s, e) => AbrirNavegador();
    }

    static void Sair()
    {
        if (VerificarProcessamentos() != null)
        {
            var r = MessageBox.Show("Há um processamento em andamento. Ele CONTINUA rodando em segundo plano depois que você sair.\n" +
                                    "Para acompanhar de novo, é só abrir o Drone Photogrammetry Studio.\n\n" +
                                    "(Para interromper o processamento, use \"Cancelar\" na interface.)\n\nFechar a interface agora?",
                                    "Drone Photogrammetry Studio", MessageBoxButtons.YesNo, MessageBoxIcon.Information);
            if (r != DialogResult.Yes) return;
        }
        Encerrar(true);
    }

    // Consulta os processamentos: atualiza a dica do ícone e avisa quando um termina.
    // Devolve "projeto: etapa (x%)" do processamento ativo, ou null.
    static string VerificarProcessamentos()
    {
        string json = Baixar(Url + "api/processamentos");
        if (json == null) return null;
        string ativo = null;
        var atuais = new Dictionary<string, string>();
        try
        {
            var lista = (object[])new JavaScriptSerializer().DeserializeObject(json);
            foreach (Dictionary<string, object> p in lista)
            {
                string projeto = Convert.ToString(p["projeto"]);
                string estado = Convert.ToString(p["estado"]);
                atuais[projeto] = estado;
                if (estado == "rodando" || estado == "preparando")
                    ativo = projeto + ": " + Convert.ToString(p["etapa_nome"]) + " (" + Convert.ToString(p["pct"]) + "%)";
                string antes;
                if (ultimosEstados != null && ultimosEstados.TryGetValue(projeto, out antes) &&
                    (antes == "rodando" || antes == "preparando") && antes != estado && icone != null)
                {
                    string msg = estado == "concluido" ? "Processamento concluído. Clique para ver os resultados." :
                                 estado == "cancelado" ? "Processamento cancelado." :
                                 "O processamento parou (" + estado + "). Abra a interface para ver o motivo e retomar.";
                    icone.ShowBalloonTip(10000, "Studio — " + projeto, msg, estado == "concluido" ? ToolTipIcon.Info : ToolTipIcon.Warning);
                }
            }
        }
        catch { return null; }
        ultimosEstados = atuais;
        if (icone != null)
        {
            string dica = ativo != null ? "Studio — " + ativo : "Drone Photogrammetry Studio";
            icone.Text = dica.Length > 63 ? dica.Substring(0, 63) : dica;
        }
        return ativo;
    }

    static void Encerrar(bool sairDoPrograma)
    {
        if (servidor != null && !servidor.HasExited)
        {
            // derruba o servidor e tudo o que ele iniciou (inclusive um processamento do ODM)
            var tk = new ProcessStartInfo(Path.Combine(Environment.SystemDirectory, "taskkill.exe"), "/PID " + servidor.Id + " /T /F");
            tk.CreateNoWindow = true;
            tk.UseShellExecute = false;
            using (var p = Process.Start(tk)) p.WaitForExit(10000);
        }
        if (icone != null) icone.Visible = false;
        if (sairDoPrograma) Application.Exit();
    }

    static void ServidorCaiu()
    {
        if (icone == null || !icone.Visible) return;
        icone.Visible = false;
        MessageBox.Show("O servidor da interface foi encerrado inesperadamente.\nVeja o registro em:\n" + Path.Combine(pastaOdm, "interface", "servidor.log"),
                        "Drone Photogrammetry Studio", MessageBoxButtons.OK, MessageBoxIcon.Error);
        Application.Exit();
    }

    static bool ServidorRespondendo()
    {
        return Baixar(Url + "api/projetos") != null;
    }

    static string Baixar(string url)
    {
        try
        {
            var req = (HttpWebRequest)WebRequest.Create(url);
            req.Timeout = 1500;
            req.Proxy = null;
            using (var resp = (HttpWebResponse)req.GetResponse())
            using (var sr = new StreamReader(resp.GetResponseStream()))
                return sr.ReadToEnd();
        }
        catch { return null; }
    }

    static void AbrirNavegador()
    {
        try { Process.Start(Url); } catch { }
    }
}
