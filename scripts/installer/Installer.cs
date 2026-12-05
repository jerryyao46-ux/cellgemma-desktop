using System;
using System.Collections.Generic;
using System.Diagnostics;
using System.Globalization;
using System.IO;
using System.IO.Compression;
using System.Net;
using System.Reflection;
using System.Runtime.InteropServices;
using System.Security.Cryptography;
using System.Text;
using System.Text.RegularExpressions;
using System.Threading;
using System.Threading.Tasks;
using System.Web.Script.Serialization;
using System.Windows.Forms;
using System.Drawing;

[assembly: AssemblyTitle("CellGemma Desktop 安装程序")]
[assembly: AssemblyProduct("CellGemma Desktop")]
[assembly: AssemblyCompany("CellGemma Desktop")]
[assembly: AssemblyVersion("1.2.0.0")]
[assembly: AssemblyFileVersion("1.2.0.0")]

namespace CellGemma.Installer
{
    internal sealed class Part
    {
        public string Name, Sha256, Url;
        public long Bytes;
    }

    internal sealed class Manifest
    {
        public const string ResourceName = "CellGemma.Installer.Manifest.json";
        public const string Repository = "jerryyao46-ux/cellgemma-desktop";
        public string Version, Tag, ArchiveName, ArchiveSha256, Root, Executable, Flavor;
        public long ArchiveBytes, RequiredFreeBytes;
        public int MaxRelativePathChars;
        public readonly List<Part> Parts = new List<Part>();
        public string ReleaseUrl { get { return "https://github.com/" + Repository + "/releases/tag/" + Tag; } }

        public static Manifest Embedded()
        {
            using (Stream stream = Assembly.GetExecutingAssembly().GetManifestResourceStream(ResourceName))
            {
                if (stream == null) throw new InvalidDataException("安装清单资源缺失。");
                using (StreamReader reader = new StreamReader(stream, Encoding.UTF8, true)) return Parse(reader.ReadToEnd(), false);
            }
        }
        public static Manifest Parse(string json, bool fixture)
        {
            JavaScriptSerializer serializer = new JavaScriptSerializer();
            serializer.MaxJsonLength = 4 * 1024 * 1024;
            Dictionary<string, object> d = serializer.DeserializeObject(json) as Dictionary<string, object>;
            if (d == null) throw new InvalidDataException("安装清单应为JSON对象。");
            if (Number(d, "format") != 1) throw new InvalidDataException("安装清单format应为1。");
            Manifest m = new Manifest();
            m.Version = Text(d, "version"); m.Tag = Text(d, "release_tag");
            m.Flavor = d.ContainsKey("flavor") ? Text(d, "flavor") : "full";
            if (m.Flavor != "full" && m.Flavor != "app") throw new InvalidDataException("flavor应为full或app。");
            if (m.Version != "1.2.0" || m.Tag != "v" + m.Version || Text(d, "repository") != Repository)
                throw new InvalidDataException("安装清单版本或仓库不匹配。");
            Dictionary<string, object> a = Required(d, "archive") as Dictionary<string, object>;
            if (a == null) throw new InvalidDataException("archive字段无效。");
            m.ArchiveName = Text(a, "name"); m.ArchiveBytes = Number(a, "bytes");
            m.ArchiveSha256 = HashText(a, "sha256"); m.Root = Text(a, "root_directory"); m.Executable = Text(a, "executable");
            SafeComponent(m.Root); SafeComponent(m.Executable); SafeComponent(m.ArchiveName);
            if (m.Root != "CellGemma Desktop" || m.Executable != "CellGemma Desktop.exe" ||
                m.ArchiveName != "CellGemma-Desktop-v" + m.Version + "-Windows-x64-" + (m.Flavor == "full" ? "Full" : "App") + ".zip" || m.ArchiveBytes <= 0)
                throw new InvalidDataException("archive名称、根目录、程序或大小不匹配。");
            m.RequiredFreeBytes = Number(d, "required_free_bytes");
            if (m.RequiredFreeBytes < m.ArchiveBytes || m.RequiredFreeBytes > 1000000000000000L)
                throw new InvalidDataException("磁盘空间要求无效。");
            long maxChars = d.ContainsKey("max_relative_path_chars") ? Number(d, "max_relative_path_chars") : 195;
            if (maxChars < m.Root.Length + 1 + m.Executable.Length || maxChars > 239)
                throw new InvalidDataException("max_relative_path_chars无效。");
            m.MaxRelativePathChars = (int)maxChars;
            object[] parts = Required(d, "parts") as object[];
            if (parts == null || parts.Length == 0 || parts.Length > 999) throw new InvalidDataException("分卷数量无效。");
            long total = 0;
            for (int i = 0; i < parts.Length; i++)
            {
                Dictionary<string, object> p = parts[i] as Dictionary<string, object>;
                if (p == null) throw new InvalidDataException("分卷字段无效。");
                Part part = new Part();
                part.Name = Text(p, "name"); part.Bytes = Number(p, "bytes"); part.Sha256 = HashText(p, "sha256"); part.Url = Text(p, "url");
                if (part.Name != m.ArchiveName + "." + (i + 1).ToString("D3", CultureInfo.InvariantCulture))
                    throw new InvalidDataException("分卷名称必须从001连续编号。");
                if (part.Bytes <= 0 || part.Bytes >= 2147483648L) throw new InvalidDataException("每个分卷应小于2GiB。");
                Uri uri;
                if (!Uri.TryCreate(part.Url, UriKind.Absolute, out uri) || !String.IsNullOrEmpty(uri.UserInfo) || !String.IsNullOrEmpty(uri.Fragment))
                    throw new InvalidDataException("分卷URL无效。");
                if (fixture)
                {
                    if (!IsLoopback(uri) || (uri.Scheme != "http" && uri.Scheme != "https")) throw new InvalidDataException("测试下载仅接受loopback URL。");
                }
                else
                {
                    string expected = "https://github.com/" + Repository + "/releases/download/" + m.Tag + "/" + part.Name;
                    if (!String.Equals(part.Url, expected, StringComparison.Ordinal)) throw new InvalidDataException("分卷URL应指向固定GitHub Release。");
                }
                total = checked(total + part.Bytes); m.Parts.Add(part);
            }
            if (total != m.ArchiveBytes) throw new InvalidDataException("分卷总大小与ZIP大小不符。");
            return m;
        }
        internal static bool IsLoopback(Uri uri)
        {
            IPAddress ip;
            return String.Equals(uri.Host, "localhost", StringComparison.OrdinalIgnoreCase) ||
                (IPAddress.TryParse(uri.Host, out ip) && IPAddress.IsLoopback(ip));
        }
        private static object Required(Dictionary<string, object> d, string key)
        {
            object value;
            if (!d.TryGetValue(key, out value) || value == null) throw new InvalidDataException("清单缺少字段：" + key);
            return value;
        }
        private static string Text(Dictionary<string, object> d, string key)
        {
            string value = Required(d, key) as string;
            if (String.IsNullOrEmpty(value)) throw new InvalidDataException("清单字符串无效：" + key);
            return value;
        }
        private static long Number(Dictionary<string, object> d, string key)
        {
            object value = Required(d, key);
            if (!(value is int) && !(value is long) && !(value is decimal)) throw new InvalidDataException("清单整数无效：" + key);
            decimal number = Convert.ToDecimal(value, CultureInfo.InvariantCulture);
            if (Decimal.Truncate(number) != number || number > Int64.MaxValue || number < Int64.MinValue)
                throw new InvalidDataException("清单整数越界：" + key);
            return (long)number;
        }
        private static string HashText(Dictionary<string, object> d, string key)
        {
            string hash = Text(d, key);
            if (!Regex.IsMatch(hash, "\\A[0-9a-fA-F]{64}\\z")) throw new InvalidDataException("SHA256必须是64位十六进制。");
            return hash.ToLowerInvariant();
        }
        internal static void SafeComponent(string name)
        {
            if (String.IsNullOrEmpty(name) || name == "." || name == ".." || name.IndexOfAny(Path.GetInvalidFileNameChars()) >= 0 ||
                name.EndsWith(".", StringComparison.Ordinal) || name.EndsWith(" ", StringComparison.Ordinal) ||
                Regex.IsMatch(name, "\\A(CON|PRN|AUX|NUL|COM[1-9]|LPT[1-9])(?:\\.|\\z)", RegexOptions.IgnoreCase))
                throw new InvalidDataException("不支持的路径名称：" + name);
        }
    }

    internal sealed class InstallReport
    {
        public bool success, cancelled, archive_verified;
        public string error, final_path, version, phase, retained_stage;
        public long downloaded_bytes, resumed_bytes, archive_bytes;
        public int range_requests, restarted_downloads, quarantined_files, verified_parts, extracted_files, retries;
    }
    internal sealed class ProgressState
    {
        public string Text;
        public long Current, CurrentTotal;
        public int Overall;
        public ProgressState(string text, long current, long total, int overall) { Text = text; Current = current; CurrentTotal = total; Overall = overall; }
    }
    internal sealed class InstallOptions
    {
        public string Destination, OfflineDirectory;
        public bool Fixture = false;
        public long CancelAfterBytes = 0;
        public int RetryDelayMs = 1000;
    }

    // A seekable, bounded ZIP view over verified pieces. No extra full-size ZIP is stored.
    internal sealed class SegmentedStream : Stream
    {
        private readonly string[] paths;
        private readonly long[] starts, sizes;
        private readonly long length;
        private long position;
        private int openIndex = -1;
        private FileStream opened;
        public SegmentedStream(IList<string> files, IList<Part> parts)
        {
            paths = new string[files.Count]; starts = new long[files.Count]; sizes = new long[files.Count];
            long offset = 0;
            for (int i = 0; i < files.Count; i++) { paths[i] = files[i]; starts[i] = offset; sizes[i] = parts[i].Bytes; offset = checked(offset + sizes[i]); }
            length = offset;
        }
        public override bool CanRead { get { return true; } }
        public override bool CanSeek { get { return true; } }
        public override bool CanWrite { get { return false; } }
        public override long Length { get { return length; } }
        public override long Position { get { return position; } set { Seek(value, SeekOrigin.Begin); } }
        public override int Read(byte[] buffer, int offset, int count)
        {
            if (buffer == null) throw new ArgumentNullException("buffer");
            if (offset < 0 || count < 0 || offset > buffer.Length - count) throw new ArgumentOutOfRangeException();
            if (position >= length || count == 0) return 0;
            int index = 0;
            while (index < starts.Length - 1 && position >= starts[index] + sizes[index]) index++;
            if (openIndex != index)
            {
                if (opened != null) opened.Dispose();
                opened = new FileStream(paths[index], FileMode.Open, FileAccess.Read, FileShare.Read, 1024 * 1024, FileOptions.RandomAccess);
                openIndex = index;
                if (opened.Length != sizes[index]) throw new InvalidDataException("校验后的分卷大小发生变化。");
            }
            opened.Position = position - starts[index];
            int wanted = (int)Math.Min((long)count, sizes[index] - opened.Position);
            int read = opened.Read(buffer, offset, wanted);
            if (read == 0 && wanted > 0) throw new EndOfStreamException("分卷意外结束。");
            position += read; return read;
        }
        public override long Seek(long offset, SeekOrigin origin)
        {
            long next = origin == SeekOrigin.Begin ? offset : origin == SeekOrigin.Current ? checked(position + offset) : checked(length + offset);
            if (next < 0 || next > length) throw new IOException("ZIP seek越界。");
            position = next; return next;
        }
        public override void Flush() { }
        public override void SetLength(long value) { throw new NotSupportedException(); }
        public override void Write(byte[] buffer, int offset, int count) { throw new NotSupportedException(); }
        protected override void Dispose(bool disposing) { if (disposing && opened != null) opened.Dispose(); base.Dispose(disposing); }
    }

    internal sealed class Engine
    {
        private readonly Manifest manifest;
        private readonly InstallOptions options;
        private readonly CancellationToken token;
        private readonly Action<ProgressState> progress;
        internal readonly InstallReport Report = new InstallReport();
        private string destination, cache, stage;
        private long completedParts;
        private int partIndex;
        private DateTime lastProgress = DateTime.MinValue;
        internal Engine(Manifest manifest, InstallOptions options, CancellationToken token, Action<ProgressState> progress)
        {
            this.manifest = manifest; this.options = options; this.token = token; this.progress = progress;
            Report.version = manifest.Version; Report.archive_bytes = manifest.ArchiveBytes;
        }
        public InstallReport Run()
        {
            try
            {
                Report.phase = "prepare";
                destination = ValidateDestination(manifest, options.Destination);
                Report.final_path = Path.Combine(destination, manifest.Root);
                Directory.CreateDirectory(destination); RejectReparseAncestors(destination);
                CheckFree(destination, manifest.RequiredFreeBytes);
                string lockPath = Path.Combine(destination, ".cellgemma-install.lock"); RejectReparseAncestors(lockPath);
                using (FileStream installLock = new FileStream(lockPath, FileMode.OpenOrCreate, FileAccess.ReadWrite, FileShare.None))
                {
                    CheckFinalAbsent();
                    cache = Path.Combine(destination, "download-cache", manifest.Version + "-" + manifest.ArchiveSha256.Substring(0, 12));
                    RejectReparseAncestors(cache); Directory.CreateDirectory(cache);
                    List<string> files = new List<string>();
                    Report.phase = "parts";
                    for (int i = 0; i < manifest.Parts.Count; i++)
                    {
                        token.ThrowIfCancellationRequested(); partIndex = i;
                        files.Add(ObtainPart(manifest.Parts[i]));
                        completedParts += manifest.Parts[i].Bytes; Report.verified_parts++;
                    }
                    Report.phase = "archive-hash";
                    using (SegmentedStream zipStream = new SegmentedStream(files, manifest.Parts))
                    {
                        string actual = Hash(zipStream, delegate(long done) { Notify("正在核对完整ZIP SHA256", done, manifest.ArchiveBytes, 70 + (int)(done * 10.0 / manifest.ArchiveBytes), false); });
                        if (actual != manifest.ArchiveSha256) throw new InvalidDataException("完整ZIP SHA256不匹配；分卷缓存已保留，请核对Release清单。");
                        Report.archive_verified = true; zipStream.Position = 0;
                        Report.phase = "zip-preflight";
                        using (ZipArchive zip = new ZipArchive(zipStream, ZipArchiveMode.Read, true))
                        {
                            long expanded = Preflight(zip);
                            CheckFree(destination, checked(expanded + (options.Fixture ? 4096L : 256L * 1024 * 1024)));
                            token.ThrowIfCancellationRequested(); CheckFinalAbsent();
                            stage = Path.Combine(destination, ".cg-" + Guid.NewGuid().ToString("N").Substring(0, 8));
                            if (Directory.Exists(stage) || File.Exists(stage)) throw new IOException("暂存目录已存在，请重试。");
                            Directory.CreateDirectory(stage);
                            Report.phase = "extract"; Extract(zip, expanded);
                        }
                    }
                    token.ThrowIfCancellationRequested(); CheckFinalAbsent();
                    if (!File.Exists(Path.Combine(stage, manifest.Executable))) throw new InvalidDataException("解压结果缺少桌面程序。");
                    Directory.Move(stage, Report.final_path); stage = null;
                    Report.success = true; Report.phase = "complete";
                    Notify("安装完成", 1, 1, 100, true);
                }
            }
            catch (OperationCanceledException) { Report.cancelled = true; Report.error = "安装已取消。已下载分卷保留，重试可继续。"; }
            catch (Exception ex) { Report.error = ex.Message; }
            finally
            {
                if (stage != null && Directory.Exists(stage))
                {
                    try
                    {
                        // Only this run's generated staging directory is ever deleted.
                        if (String.Equals(Path.GetDirectoryName(Path.GetFullPath(stage)), destination, StringComparison.OrdinalIgnoreCase) &&
                            Regex.IsMatch(Path.GetFileName(stage), "\\A\\.cg-[0-9a-f]{8}\\z"))
                        { RejectReparseAncestors(stage); Directory.Delete(stage, true); }
                    }
                    catch { Report.retained_stage = stage; }
                }
            }
            return Report;
        }
        internal static string ValidateDestination(Manifest m, string raw)
        {
            if (String.IsNullOrWhiteSpace(raw)) throw new IOException("请选择安装目录。");
            string path = Path.GetFullPath(raw).TrimEnd(Path.DirectorySeparatorChar, Path.AltDirectorySeparatorChar);
            if (path.Length < 3 || path.StartsWith("\\\\", StringComparison.Ordinal) || path.IndexOf(':', 2) >= 0)
                throw new IOException("请选择本机磁盘中的普通目录，不使用盘符根目录或网络路径。");
            foreach (string segment in path.Substring(3).Split(new char[] { '\\', '/' }, StringSplitOptions.RemoveEmptyEntries)) Manifest.SafeComponent(segment);
            if (path.Length + 1 + m.MaxRelativePathChars >= 240)
                throw new PathTooLongException("安装目录过长。完整解压路径需少于240字符，请选择更短目录，例如 C:\\CellGemma。");
            if (File.Exists(path)) throw new IOException("所选路径是文件，请选择目录。");
            RejectReparseAncestors(path);
            string final = Path.Combine(path, m.Root);
            if (Directory.Exists(final) || File.Exists(final)) throw new IOException("目标位置已存在 CellGemma Desktop。请选新目录；现有程序和data将保持原样。");
            return path;
        }
        private void CheckFinalAbsent()
        {
            if (Directory.Exists(Report.final_path) || File.Exists(Report.final_path))
                throw new IOException("目标位置已存在 CellGemma Desktop。请选新目录；现有程序和data将保持原样。");
        }
        internal static void RejectReparseAncestors(string path)
        {
            string current = Path.GetFullPath(path);
            while (!String.IsNullOrEmpty(current))
            {
                if ((Directory.Exists(current) || File.Exists(current)) && (File.GetAttributes(current) & FileAttributes.ReparsePoint) != 0)
                    throw new IOException("安装路径含链接或重解析目录，请选择普通本机目录。");
                string parent = Path.GetDirectoryName(current);
                if (parent == current) break; current = parent;
            }
        }
        private static void CheckFree(string path, long needed)
        {
            DriveInfo drive = new DriveInfo(Path.GetPathRoot(path));
            if (!drive.IsReady || drive.AvailableFreeSpace < needed)
                throw new IOException("磁盘空间不足，当前阶段需至少 " + (needed / 1000000000.0).ToString("F1", CultureInfo.InvariantCulture) + " GB 可用空间。");
        }
        private void Notify(string text, long current, long total, int overall, bool force)
        {
            if (progress == null) return;
            DateTime now = DateTime.UtcNow;
            if (!force && (now - lastProgress).TotalMilliseconds < 100) return;
            lastProgress = now; progress(new ProgressState(text, current, total, Math.Min(100, Math.Max(0, overall))));
        }
        private int DownloadOverall(long current) { return (int)(70.0 * (completedParts + current) / manifest.ArchiveBytes); }
        private string PartLabel(string verb) { return verb + "第 " + (partIndex + 1) + " / " + manifest.Parts.Count + " 卷"; }
        private string ObtainPart(Part part)
        {
            string final = Path.Combine(cache, part.Name), partial = final + ".part";
            RejectReparseAncestors(final); RejectReparseAncestors(partial);
            if (File.Exists(final))
            {
                if (VerifyFile(final, part)) return final;
                Quarantine(final);
            }
            string offline = Path.Combine(options.OfflineDirectory, part.Name);
            if (File.Exists(offline) && !String.Equals(offline, final, StringComparison.OrdinalIgnoreCase))
            {
                if (VerifyFile(offline, part)) return offline;
                Notify("安装器同目录分卷校验失败，重新下载：" + part.Name, 0, part.Bytes, DownloadOverall(0), true);
            }
            if (File.Exists(partial))
            {
                long length = new FileInfo(partial).Length;
                if (length == part.Bytes && VerifyFile(partial, part)) { File.Move(partial, final); return final; }
                if (length >= part.Bytes) Quarantine(partial);
            }
            for (int attempt = 0; attempt < 4; attempt++)
            {
                token.ThrowIfCancellationRequested();
                try
                {
                    Download(part, partial);
                    if (!VerifyFile(partial, part)) { Quarantine(partial); throw new InvalidDataException("分卷SHA256不匹配：" + part.Name); }
                    File.Move(partial, final); return final;
                }
                catch (OperationCanceledException) { throw; }
                catch (Exception ex)
                {
                    token.ThrowIfCancellationRequested();
                    if (!(ex is IOException) && !(ex is WebException)) throw;
                    if (attempt == 3) throw new IOException("下载或校验失败：" + part.Name + "\r\n" + ex.Message + "\r\n可重试，或打开Release网页下载全部分卷，放到安装器旁离线安装。", ex);
                    Report.retries++;
                    Notify("下载重试 " + (attempt + 1) + " / 3：" + ex.Message, 0, part.Bytes, DownloadOverall(0), true);
                    int delay = Math.Min(8000, options.RetryDelayMs * (1 << attempt));
                    if (token.WaitHandle.WaitOne(delay)) token.ThrowIfCancellationRequested();
                }
            }
            throw new IOException("下载未完成。");
        }
        private bool VerifyFile(string path, Part part)
        {
            token.ThrowIfCancellationRequested();
            if (new FileInfo(path).Length != part.Bytes) return false;
            using (FileStream file = new FileStream(path, FileMode.Open, FileAccess.Read, FileShare.Read, 1024 * 1024, FileOptions.SequentialScan))
                return Hash(file, delegate(long done) { Notify(PartLabel("校验"), done, part.Bytes, DownloadOverall(done), false); }) == part.Sha256;
        }
        private string Hash(Stream stream, Action<long> update)
        {
            using (SHA256 sha = SHA256.Create())
            {
                byte[] buffer = new byte[1024 * 1024]; long total = 0; int read;
                while ((read = stream.Read(buffer, 0, buffer.Length)) != 0)
                {
                    token.ThrowIfCancellationRequested(); sha.TransformBlock(buffer, 0, read, null, 0); total += read; if (update != null) update(total);
                }
                token.ThrowIfCancellationRequested(); sha.TransformFinalBlock(new byte[0], 0, 0);
                return BitConverter.ToString(sha.Hash).Replace("-", "").ToLowerInvariant();
            }
        }
        private void Quarantine(string path)
        {
            RejectReparseAncestors(path);
            string invalid = path + ".invalid-" + Guid.NewGuid().ToString("N").Substring(0, 8);
            File.Move(path, invalid); Report.quarantined_files++;
        }
        private bool AllowedRedirect(Uri uri)
        {
            if (!String.IsNullOrEmpty(uri.UserInfo) || !String.IsNullOrEmpty(uri.Fragment)) return false;
            if (options.Fixture) return Manifest.IsLoopback(uri) && (uri.Scheme == "http" || uri.Scheme == "https");
            return uri.Scheme == "https" && uri.IsDefaultPort &&
                (uri.Host == "github.com" || uri.Host == "release-assets.githubusercontent.com" || uri.Host == "objects.githubusercontent.com" || uri.Host == "github-releases.githubusercontent.com");
        }
        private void Download(Part part, string partial)
        {
            long offset = File.Exists(partial) ? new FileInfo(partial).Length : 0;
            if (offset > part.Bytes) { Quarantine(partial); offset = 0; }
            Uri uri = new Uri(part.Url);
            for (int redirects = 0; redirects <= 8; redirects++)
            {
                token.ThrowIfCancellationRequested();
                if (!AllowedRedirect(uri)) throw new InvalidDataException("下载重定向目标不在允许列表中。");
                HttpWebRequest request = (HttpWebRequest)WebRequest.Create(uri);
                request.Proxy = WebRequest.DefaultWebProxy;
                request.UserAgent = "CellGemma-Desktop-Installer/1.2.0";
                request.AllowAutoRedirect = false; request.Timeout = 30000; request.ReadWriteTimeout = 30000;
                request.AutomaticDecompression = DecompressionMethods.None;
                if (offset > 0) { request.AddRange(offset); Report.range_requests++; }
                using (CancellationTokenRegistration registration = token.Register(delegate { request.Abort(); }))
                using (HttpWebResponse response = (HttpWebResponse)request.GetResponse())
                {
                    int status = (int)response.StatusCode;
                    if (status == 301 || status == 302 || status == 303 || status == 307 || status == 308)
                    {
                        string location = response.Headers[HttpResponseHeader.Location];
                        if (String.IsNullOrEmpty(location)) throw new IOException("下载重定向缺少Location。");
                        uri = new Uri(uri, location); continue;
                    }
                    long responseExpected;
                    if (status == 206)
                    {
                        Match match = Regex.Match(response.Headers[HttpResponseHeader.ContentRange] ?? "", "\\Abytes ([0-9]+)-([0-9]+)/([0-9]+)\\z");
                        long start, end, total;
                        if (!match.Success || !Int64.TryParse(match.Groups[1].Value, out start) || !Int64.TryParse(match.Groups[2].Value, out end) ||
                            !Int64.TryParse(match.Groups[3].Value, out total) || start != offset || end < start || end >= part.Bytes || total != part.Bytes)
                            throw new InvalidDataException("HTTP Content-Range与续传位置不匹配；保留原分卷，未追加响应。");
                        responseExpected = end - start + 1; Report.resumed_bytes += offset;
                    }
                    else if (status == 200)
                    {
                        if (offset > 0) { Report.restarted_downloads++; offset = 0; }
                        responseExpected = part.Bytes;
                    }
                    else throw new IOException("下载HTTP状态异常：" + status);
                    if (response.ContentLength >= 0 && response.ContentLength != responseExpected)
                        throw new InvalidDataException("HTTP Content-Length与清单或Range不符。");
                    using (Stream input = response.GetResponseStream())
                    using (FileStream output = new FileStream(partial, offset == 0 ? FileMode.Create : FileMode.Open, FileAccess.Write, FileShare.None, 1024 * 1024))
                    {
                        if (output.Length != offset && offset != 0) throw new IOException("续传分卷在下载前发生变化。");
                        output.Position = offset;
                        byte[] buffer = new byte[128 * 1024]; long received = 0; int read;
                        while ((read = input.Read(buffer, 0, buffer.Length)) > 0)
                        {
                            token.ThrowIfCancellationRequested();
                            if (received + read > responseExpected || output.Position + read > part.Bytes) throw new InvalidDataException("HTTP响应超出预期分卷长度。");
                            output.Write(buffer, 0, read); received += read; Report.downloaded_bytes += read;
                            Notify(PartLabel("下载"), output.Position, part.Bytes, DownloadOverall(output.Position), false);
                            if (options.Fixture && options.CancelAfterBytes > 0 && Report.downloaded_bytes >= options.CancelAfterBytes) throw new OperationCanceledException();
                        }
                        output.Flush(); token.ThrowIfCancellationRequested();
                        if (received != responseExpected || output.Length != part.Bytes) throw new EndOfStreamException("下载连接提前结束，将从已保存位置继续。");
                    }
                    return;
                }
            }
            throw new IOException("下载重定向次数过多。");
        }
        private string EntryRelative(ZipArchiveEntry entry)
        {
            string name = entry.FullName.Replace('\\', '/');
            if (name.StartsWith("/", StringComparison.Ordinal) || name.IndexOf(':') >= 0) throw new InvalidDataException("ZIP含绝对路径：" + entry.FullName);
            string trimmed = name.TrimEnd('/');
            string[] segments = trimmed.Split('/');
            if (segments.Length == 0 || segments[0] != manifest.Root) throw new InvalidDataException("ZIP根目录与清单不符：" + entry.FullName);
            foreach (string segment in segments) Manifest.SafeComponent(segment);
            if (trimmed.Length > manifest.MaxRelativePathChars) throw new PathTooLongException("ZIP路径超过清单声明长度：" + entry.FullName);
            if (((entry.ExternalAttributes >> 16) & 0xF000) == 0xA000 || (entry.ExternalAttributes & 0x400) != 0)
                throw new InvalidDataException("ZIP含链接或重解析项：" + entry.FullName);
            string full = Path.GetFullPath(Path.Combine(destination, trimmed.Replace('/', Path.DirectorySeparatorChar)));
            string root = Path.Combine(destination, manifest.Root) + Path.DirectorySeparatorChar;
            if (!full.StartsWith(root, StringComparison.OrdinalIgnoreCase) && full != root.TrimEnd(Path.DirectorySeparatorChar)) throw new InvalidDataException("ZIP路径越界。");
            if (full.Length >= 240) throw new PathTooLongException("完整解压路径需少于240字符，请选择更短目录。");
            return segments.Length == 1 ? "" : trimmed.Substring(manifest.Root.Length + 1).Replace('/', Path.DirectorySeparatorChar);
        }
        private long Preflight(ZipArchive zip)
        {
            if (zip.Entries.Count > 250000) throw new InvalidDataException("ZIP条目数量超出安装包上限。");
            long total = 0; bool executable = false;
            HashSet<string> entries = new HashSet<string>(StringComparer.OrdinalIgnoreCase);
            HashSet<string> files = new HashSet<string>(StringComparer.OrdinalIgnoreCase);
            foreach (ZipArchiveEntry entry in zip.Entries)
            {
                token.ThrowIfCancellationRequested(); string relative = EntryRelative(entry);
                bool directory = entry.FullName.EndsWith("/", StringComparison.Ordinal) || entry.FullName.EndsWith("\\", StringComparison.Ordinal);
                if (relative.Length == 0 && !directory) throw new InvalidDataException("ZIP根条目应为目录。");
                if (!entries.Add(relative)) throw new InvalidDataException("ZIP含重复路径：" + entry.FullName);
                if (directory && entry.Length != 0) throw new InvalidDataException("ZIP目录项含数据。");
                if (!directory) { files.Add(relative); total = checked(total + entry.Length); }
                if (relative == manifest.Executable && !directory && entry.Length > 0) executable = true;
            }
            foreach (string entry in entries)
            {
                if (entry.Length == 0) continue;
                string parent = Path.GetDirectoryName(entry);
                while (!String.IsNullOrEmpty(parent))
                {
                    if (files.Contains(parent)) throw new InvalidDataException("ZIP文件/目录路径冲突：" + entry);
                    parent = Path.GetDirectoryName(parent);
                }
            }
            if (!executable) throw new InvalidDataException("ZIP中缺少桌面程序。");
            return total;
        }
        private void Extract(ZipArchive zip, long expanded)
        {
            long done = 0; byte[] buffer = new byte[1024 * 1024];
            foreach (ZipArchiveEntry entry in zip.Entries)
            {
                token.ThrowIfCancellationRequested(); string relative = EntryRelative(entry);
                if (relative.Length == 0) continue;
                string target = Path.GetFullPath(Path.Combine(stage, relative));
                if (!target.StartsWith(stage + Path.DirectorySeparatorChar, StringComparison.OrdinalIgnoreCase) || target.Length >= 240)
                    throw new InvalidDataException("ZIP暂存路径越界或过长。");
                bool directory = entry.FullName.EndsWith("/", StringComparison.Ordinal) || entry.FullName.EndsWith("\\", StringComparison.Ordinal);
                if (directory) { Directory.CreateDirectory(target); continue; }
                Directory.CreateDirectory(Path.GetDirectoryName(target)); RejectReparseAncestors(target);
                using (Stream input = entry.Open())
                using (FileStream output = new FileStream(target, FileMode.CreateNew, FileAccess.Write, FileShare.None, 1024 * 1024))
                {
                    int read; long fileBytes = 0;
                    while ((read = input.Read(buffer, 0, buffer.Length)) > 0)
                    {
                        token.ThrowIfCancellationRequested();
                        if (fileBytes + read > entry.Length) throw new InvalidDataException("ZIP展开长度超过条目声明。");
                        output.Write(buffer, 0, read); fileBytes += read; done += read;
                        Notify("解压：" + relative, done, expanded, 80 + (int)(expanded == 0 ? 20 : done * 20.0 / expanded), false);
                    }
                    if (fileBytes != entry.Length) throw new InvalidDataException("ZIP条目展开长度不匹配。");
                }
                Report.extracted_files++;
            }
        }
    }

    internal sealed class SetupForm : Form
    {
        private readonly Manifest manifest;
        private readonly TextBox destination = new TextBox();
        private readonly Label location = new Label(), status = new Label(), sizes = new Label();
        private readonly ProgressBar current = new ProgressBar(), total = new ProgressBar();
        private readonly Button browse = new Button(), install = new Button(), cancel = new Button(), launch = new Button();
        private readonly CheckBox shortcut = new CheckBox();
        private CancellationTokenSource cancellation;
        private bool running, complete;
        private string installedPath;
        public SetupForm(Manifest manifest)
        {
            this.manifest = manifest; Text = "CellGemma Desktop " + manifest.Version + " 安装程序";
            ClientSize = new Size(680, 470); MinimumSize = new Size(696, 509); MaximumSize = new Size(696, 509);
            Font = new Font("Microsoft YaHei UI", 9F); StartPosition = FormStartPosition.CenterScreen;
            try { Icon = Icon.ExtractAssociatedIcon(Assembly.GetExecutingAssembly().Location); } catch { }
            Label title = new Label { Text = manifest.Flavor == "full" ? "安装完整离线模型版" : "安装应用运行时版", Location = new Point(24, 20), AutoSize = true, Font = new Font(Font.FontFamily, 16F, FontStyle.Bold) };
            Label info = new Label { Text = (manifest.Flavor == "full" ? "内含 Python、PySide6、PyTorch 和模型；无需另装开发环境。" : "内含 Python、PySide6、PyTorch；首次启动后在界面中下载模型。") + "\r\n下载约 " + (manifest.ArchiveBytes / 1000000000.0).ToString("F1") + " GB，需至少 " + (manifest.RequiredFreeBytes / 1000000000.0).ToString("F0") + " GB 可用空间（缓存 + 解压）。", Location = new Point(26, 64), Size = new Size(630, 45) };
            Label pathLabel = new Label { Text = "安装位置（选择较短的本机路径）：", Location = new Point(26, 120), AutoSize = true };
            destination.SetBounds(26, 146, 530, 28);
            string normalDefault = Path.Combine(Environment.GetFolderPath(Environment.SpecialFolder.LocalApplicationData), "CellGemmaDesktop");
            destination.Text = normalDefault.Length + 1 + manifest.MaxRelativePathChars < 240 ? normalDefault :
                Path.Combine(Environment.GetFolderPath(Environment.SpecialFolder.LocalApplicationData), "CG");
            browse.Text = "浏览…"; browse.SetBounds(568, 145, 86, 30);
            location.SetBounds(26, 182, 630, 42); location.AutoEllipsis = true;
            shortcut.Text = "完成后创建桌面快捷方式"; shortcut.SetBounds(26, 226, 350, 24); shortcut.Checked = true;
            status.SetBounds(26, 263, 630, 42); status.Text = "点击安装。已有分卷可放在安装器旁，校验后直接离线使用。";
            current.SetBounds(26, 312, 628, 16); total.SetBounds(26, 341, 628, 19);
            sizes.SetBounds(26, 367, 630, 22); sizes.Text = "上方：当前卷/阶段；下方：总进度";
            install.Text = "下载并安装"; install.SetBounds(292, 414, 115, 32);
            cancel.Text = "取消"; cancel.SetBounds(418, 414, 98, 32); cancel.Enabled = false;
            launch.Text = "启动程序"; launch.SetBounds(528, 414, 126, 32); launch.Enabled = false;
            LinkLabel release = new LinkLabel { Text = "Release / 手动下载", Location = new Point(26, 421), AutoSize = true };
            release.LinkClicked += delegate { Process.Start(new ProcessStartInfo(manifest.ReleaseUrl) { UseShellExecute = true }); };
            Controls.AddRange(new Control[] { title, info, pathLabel, destination, browse, location, shortcut, status, current, total, sizes, install, cancel, launch, release });
            destination.TextChanged += delegate { UpdateLocation(); }; UpdateLocation();
            browse.Click += delegate { using (FolderBrowserDialog dialog = new FolderBrowserDialog()) { dialog.Description = "请选择安装目录；完整路径需短于240字符。"; dialog.SelectedPath = destination.Text; if (dialog.ShowDialog(this) == DialogResult.OK) destination.Text = dialog.SelectedPath; } };
            cancel.Click += delegate { if (cancellation != null) { cancellation.Cancel(); cancel.Enabled = false; status.Text = "正在取消，已下载分卷会保留…"; } };
            install.Click += async delegate { await InstallAsync(); };
            launch.Click += delegate
            {
                try { Process.Start(new ProcessStartInfo(Path.Combine(installedPath, manifest.Executable)) { WorkingDirectory = installedPath, UseShellExecute = true }); }
                catch (Exception ex) { MessageBox.Show(this, ex.Message, "启动失败", MessageBoxButtons.OK, MessageBoxIcon.Error); }
            };
            FormClosing += delegate(object sender, FormClosingEventArgs e)
            {
                if (running) { e.Cancel = true; if (MessageBox.Show(this, "安装正在进行。取消并保留下载进度？", "取消安装", MessageBoxButtons.YesNo) == DialogResult.Yes) cancellation.Cancel(); }
            };
        }
        private void UpdateLocation()
        {
            try { location.Text = "最终位置：" + Path.Combine(destination.Text, manifest.Root); }
            catch (ArgumentException) { location.Text = "请填写有效的本机目录，或点击“浏览”。"; }
        }
        private async Task InstallAsync()
        {
            if (running || complete) return;
            try { Engine.ValidateDestination(manifest, destination.Text); }
            catch (Exception ex) { MessageBox.Show(this, ex.Message, "请选择其他目录", MessageBoxButtons.OK, MessageBoxIcon.Warning); return; }
            InstallOptions options = new InstallOptions { Destination = destination.Text, OfflineDirectory = Path.GetDirectoryName(Assembly.GetExecutingAssembly().Location) };
            cancellation = new CancellationTokenSource(); running = true;
            install.Enabled = browse.Enabled = destination.Enabled = shortcut.Enabled = false; cancel.Enabled = true;
            Engine engine = new Engine(manifest, options, cancellation.Token, delegate(ProgressState p)
            {
                if (!IsDisposed && IsHandleCreated) BeginInvoke((Action)delegate
                {
                    status.Text = p.Text; current.Value = p.CurrentTotal <= 0 ? 0 : (int)Math.Min(100, p.Current * 100.0 / p.CurrentTotal);
                    total.Value = p.Overall;
                    sizes.Text = (p.Current / 1000000000.0).ToString("F2") + " / " + (p.CurrentTotal / 1000000000.0).ToString("F2") + " GB    总进度 " + p.Overall + "%";
                });
            });
            InstallReport report = await Task.Run(delegate { return engine.Run(); });
            running = false; cancel.Enabled = false; cancellation.Dispose(); cancellation = null;
            if (report.success)
            {
                complete = true; installedPath = report.final_path; launch.Enabled = true;
                current.Value = total.Value = 100; status.Text = "安装完成。点击“启动程序”运行桌面GUI。";
                sizes.Text = "下载缓存已保留，可在确认运行后手动清理 download-cache。";
                if (shortcut.Checked)
                {
                    try { CreateShortcut(installedPath, manifest.Executable); }
                    catch (Exception ex) { MessageBox.Show(this, "程序已安装；快捷方式创建失败：" + ex.Message, "安装完成", MessageBoxButtons.OK, MessageBoxIcon.Information); }
                }
            }
            else
            {
                install.Enabled = browse.Enabled = destination.Enabled = shortcut.Enabled = true; install.Text = "重试 / 继续";
                status.Text = report.cancelled ? "安装已取消，已下载分卷保留。" : "安装尚未完成；已下载分卷保留，可重试。";
                if (!report.cancelled) MessageBox.Show(this, report.error + "\r\n\r\n手动下载：" + manifest.ReleaseUrl, "安装未完成", MessageBoxButtons.OK, MessageBoxIcon.Error);
            }
        }
        private static void CreateShortcut(string folder, string executable)
        {
            string link = Path.Combine(Environment.GetFolderPath(Environment.SpecialFolder.DesktopDirectory), "CellGemma Desktop.lnk");
            if (File.Exists(link)) return;
            Type type = Type.GetTypeFromProgID("WScript.Shell");
            if (type == null) throw new IOException("Windows快捷方式组件缺失。");
            object shell = null, shortcut = null;
            try
            {
                shell = Activator.CreateInstance(type);
                shortcut = type.InvokeMember("CreateShortcut", BindingFlags.InvokeMethod, null, shell, new object[] { link });
                Type s = shortcut.GetType();
                s.InvokeMember("TargetPath", BindingFlags.SetProperty, null, shortcut, new object[] { Path.Combine(folder, executable) });
                s.InvokeMember("WorkingDirectory", BindingFlags.SetProperty, null, shortcut, new object[] { folder });
                s.InvokeMember("Description", BindingFlags.SetProperty, null, shortcut, new object[] { "CellGemma Desktop" });
                s.InvokeMember("Save", BindingFlags.InvokeMethod, null, shortcut, new object[0]);
            }
            finally
            {
                if (shortcut != null && Marshal.IsComObject(shortcut)) Marshal.FinalReleaseComObject(shortcut);
                if (shell != null && Marshal.IsComObject(shell)) Marshal.FinalReleaseComObject(shell);
            }
        }
    }

    internal static class Program
    {
        [STAThread]
        private static int Main(string[] args)
        {
            ServicePointManager.SecurityProtocol = SecurityProtocolType.Tls12;
            string reportPath = null;
            try
            {
                for (int i = 0; i < args.Length; i++) if ((args[i] == "--report-json" || args[i] == "--report") && i + 1 < args.Length) reportPath = args[i + 1];
                if (args.Length > 0)
                {
                    Dictionary<string, string> flags = ParseArgs(args);
                    bool selfTest = flags.ContainsKey("--self-test"), testInstall = flags.ContainsKey("--test-install"), silent = flags.ContainsKey("--install");
                    if ((selfTest ? 1 : 0) + (testInstall ? 1 : 0) + (silent ? 1 : 0) != 1)
                        throw new ArgumentException("请选择 --self-test 或 --install --target <目录> --report <JSON> --no-launch；交互安装请直接双击。");
                    Manifest m;
#if TEST_BUILD
                    if (silent && flags.ContainsKey("--manifest")) throw new ArgumentException("--install仅使用内置清单。");
                    m = flags.ContainsKey("--manifest") ? Manifest.Parse(File.ReadAllText(flags["--manifest"], Encoding.UTF8), true) : Manifest.Embedded();
#else
                    if (testInstall || flags.ContainsKey("--manifest") || flags.ContainsKey("--dest") || flags.ContainsKey("--offline-dir") || flags.ContainsKey("--cancel-after-bytes"))
                        throw new ArgumentException("正式安装器只使用内置发布清单；测试安装参数仅在fixture构建中启用。");
                    m = Manifest.Embedded();
#endif
                    InstallReport report;
                    if (selfTest) report = new InstallReport { success = true, version = m.Version, archive_bytes = m.ArchiveBytes, phase = "manifest-validated" };
                    else if (silent)
                    {
                        if (!flags.ContainsKey("--target")) throw new ArgumentException("静默安装需要 --target <目录>。");
                        InstallOptions options = new InstallOptions { Destination = flags["--target"],
                            OfflineDirectory = Path.GetDirectoryName(Assembly.GetExecutingAssembly().Location) };
                        Engine engine = new Engine(m, options, CancellationToken.None, null); report = engine.Run();
                    }
                    else
                    {
#if TEST_BUILD
                        if (!flags.ContainsKey("--dest")) throw new ArgumentException("测试需要 --dest。");
                        InstallOptions options = new InstallOptions { Destination = flags["--dest"], Fixture = true, RetryDelayMs = 20,
                            OfflineDirectory = flags.ContainsKey("--offline-dir") ? flags["--offline-dir"] : Path.GetDirectoryName(Assembly.GetExecutingAssembly().Location),
                            CancelAfterBytes = flags.ContainsKey("--cancel-after-bytes") ? Int64.Parse(flags["--cancel-after-bytes"], CultureInfo.InvariantCulture) : 0 };
                        Engine engine = new Engine(m, options, CancellationToken.None, null); report = engine.Run();
#else
                        throw new ArgumentException("正式安装器请直接双击启动。");
#endif
                    }
                    WriteReport(reportPath, report); return report.success ? 0 : report.cancelled ? 2 : 1;
                }
                Application.EnableVisualStyles(); Application.SetCompatibleTextRenderingDefault(false);
                Application.Run(new SetupForm(Manifest.Embedded())); return 0;
            }
            catch (Exception ex)
            {
                if (args.Length > 0)
                {
                    try { WriteReport(reportPath, new InstallReport { error = ex.Message, phase = "arguments-or-manifest" }); }
                    catch (Exception reportError) { Console.Error.WriteLine(ex.Message + "\r\n报告写入失败：" + reportError.Message); }
                    return 1;
                }
                MessageBox.Show(ex.Message, "CellGemma 安装程序", MessageBoxButtons.OK, MessageBoxIcon.Error); return 1;
            }
        }
        private static Dictionary<string, string> ParseArgs(string[] args)
        {
            Dictionary<string, string> result = new Dictionary<string, string>();
            for (int i = 0; i < args.Length; i++)
            {
                string key = args[i];
                if (result.ContainsKey(key)) throw new ArgumentException("重复命令行参数：" + key);
                if (key == "--self-test" || key == "--test-install" || key == "--install" || key == "--no-launch") result.Add(key, "true");
                else if (key == "--report-json" || key == "--report" || key == "--target" || key == "--manifest" || key == "--dest" || key == "--offline-dir" || key == "--cancel-after-bytes")
                { if (++i >= args.Length) throw new ArgumentException("缺少参数值：" + key); result.Add(key, args[i]); }
                else throw new ArgumentException("未知命令行参数：" + key);
            }
            return result;
        }
        private static void WriteReport(string path, InstallReport report)
        {
            string json = new JavaScriptSerializer().Serialize(report);
            if (!String.IsNullOrEmpty(path))
            {
                string full = Path.GetFullPath(path);
                Directory.CreateDirectory(Path.GetDirectoryName(full));
                File.WriteAllText(full, json, new UTF8Encoding(false));
            }
            else Console.WriteLine(json);
        }
    }
}
