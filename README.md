<img src="https://github.com/ccbogel/QualCoder/blob/master/qualcoder.png" width=200 height=200>

Please also read the manual here: [QualCoder Manual](https://qualcoder.org/)

# QualCoder
QualCoder is a qualitative data analysis application written in Python.

Text files can be typed in manually or loaded from docx, epub, html, md, odt, rtf, tex, txt, rtf and  PDF files. Images, video, and audio can also be imported for coding. Codes can be assigned to text, images and audio/video selections and grouped into categories in a hierarchical fashion. Various types of reports can be produced including visual coding graphs, coder comparisons, and coding frequencies. AI models like GPT-4 from OpenAI can be used to explore your data and analyze the results.  

This software has been used on MacOS and various Linux distros.
Instructions and other information are available here: [Documentation](https://qualcoder.org/).

It is best to download the Current Release from the Releases page: https://github.com/ccbogel/QualCoder/releases

If you like QualCoder please buy me a coffee ...

<a href="https://www.buymeacoffee.com/ccbogelB" target="_blank"><img src="https://cdn.buymeacoffee.com/buttons/default-orange.png" alt="Buy Me A Coffee" height="41" width="174"></a>

## INSTALLATION 

### Prerequisites
Optional: VLC for audio/video coding. 
Optional: ffmpeg installed for waveform image see here to install [ffmpeg](https://phoenixnap.com/kb/ffmpeg-windows) on Windows. 

On the first start of QualCoder, you may want to [setup the AI enhanced features](#setup-of-the-ai-features) as described below.

### Windows

You have various options, see Releases link on the right-hand side of this page:
- There is a **Windows installer** available on the release page. 
- Newer releases contain an **exe file** created on Windows 11. Double-click to run, it takes a minute to start.

On first use of the exe, Windows may ask you to allow to run QualCoder. This is because it is from an unknown publisher. It costs a lot of money to get a trusted publisher certificate - so that will not be possible for the foreseeable future. If you are uncomfortable with these warnings install from the source as detailed next.

**Alternatively, install from source:**

Use a virtual environment (commands in point 6 below). Not using a virtual environment may affect other Python software you may have installed.

1. Download and install the Python programming language. Please use a recent version on Windows.  [Python3](https://www.python.org/downloads/). Download the latest "Windows installer (64-bit)" (or the one matching your architecture) for one of the above mentioned Python versions.

IMPORTANT: in the first window of the installation mark the option "Add Python to PATH"

2. Download the QualCoder software from: https://github.com/ccbogel/QualCoder from the Green Code button. This is the newest, but not yet officially released code (occasionally coding errors creep in).  Click the green button "Code", and then "Download ZIP". **Alternatively**, choose the most recent release zip, see the right-hand side of this page for the link to Releases.

3. Unzip the folder to a location (e.g. downloads). (Tip, remove the doubled-up folder extraction QualCoder-master\QualCoder-master when asked where to extract. Just QualCoder-master). 

4. Use the Windows command prompt. Type "cmd" in the Windows Start search engine, and click on the black software "cmd.exe" - the command console for Windows. In the console type or paste, using the right-click mouse copy and paste (ctrl+v does not work)

5. In the command prompt, move (using the `cd` command) into the QualCoder folder. You should be inside the QualCoder-master folder or if using a release (the Qualcoder-4.0 folder). e.g. 

```bash
cd Downloads\QualCoder-master
```

5a. Instead of the next below commands, run the bat file which will run all these commands below, by typing this in and pressing Enter: 

`run_from_source_Windows.bat`

If you get errors using a bat file, then run the below commands instead.

6. Install the virtual environment and required python modules. 



The install may take up to 10 minutes. On some Windows systems you may need to replace the _python_ command with _py_ or _python3_ below: 

```bash
python -m venv env
env\Scripts\activate
python -m pip install --upgrade pip
python -m pip install -r requirements.txt
```

7. Start QualCoder. by moving to the the inner src folder first:

```bash
cd src
python -m qualcoder
```


8. If running QualCoder in a virtual environment, to exit the virtual environment type:

`deactivate`

The command prompt will then remove the  *(env)* wording.

**To start QualCoder again**

If you are not using a virtual environment, as long as you are in the same drive letter, eg C:

`python -m qualcoder`

If you are using a virtual environment:

`cd` to the src folder inside the Qualcoder-master (or Qualcoder release folder):

```
env\Scripts\activate
cd src
python -m qualcoder
```

## MacOS

Attached to the current release linked at the right side of this page, you will find two options ('X' representing the current version):
- **QualCoder_X_arm64.dmg**: App bundle for newer Macs with Apple Silicon (M1 ... M4 processors)
- **QualCoder_X_x86_64.dmg**: App bundle for the older Macs with Intel processor (core i5, i7, etc).

The app bundles are compiled on macOS Sequoia. They might also work on Sonoma and Ventura. If you are on an older version, consider updating your OS or install QualCoder from source as described below.

Note: We are currently not able to sign the app bundles, so you will get a warning that QualCoder is from an unregistered developer. You have to manually allow the app to be executed, if your Gatekeeper is active. Follow these steps:
- Double-click the downloaded dmg-file.
- Drag QualCoder into the link to your applications (ignore the `__main__` folder also in the window).
- Start QualCoder by double-clicking the app within your applications folder. You will get an error that QualCoder is from an unregistered developer. The app will not start.
- Go to Settings -> Privacy and Security -> Scroll down until you see a message stating QualCoder was prevented from starting. Click on "open anyway".
- From now on, QualCoder should start without issues.

- Sometimes VLC might not be detected. One solution to try is to install VLC via Homebrew.

If these app bundles do not work for you and you want to **run QualCoder from source,** follow these steps: 

**Alternatively, install from source:**

Use a virtual environment (commands in point 6 below). Not using a virtual environment may affect other Python software you may have installed.

1. Download and install the Python programming language. Please use Python 3.13 or newer version.  [Python3](https://www.python.org/downloads/macos/). Download the latest "macOS 64-bit universal2 installer" for one of the above mentioned Python versions and open it to install Python.

2. Download the QualCoder software from: https://github.com/ccbogel/QualCoder from the Green Code button. This is the newest, but not yet officially released code (occasionally coding errors creep in).  Click the green button "Code", and then "Download ZIP". **Alternatively**, choose the most recent release zip, see the right-hand side of this page for the link to Releases.

3. Unzip the folder to a location (e.g. downloads) by double-clicking it. 

4. Use the Terminal app (`Applications -> Utilities -> Terminal`).

5. In the terminal, move (using the `cd` command) into the QualCoder folder. You should be inside the QualCoder-master folder or if using a release (e.g. Qualcoder-4.0 folder). e.g. 

```bash
cd Downloads/QualCoder-master
```

6. Install the virtual environment and required python modules. 

The `python3` command uses the most recent installed version of Python. You can use a specific version on your macOS, if you have many Python versions installed, e.g. `python3.13`. To verify you are using the correct Python version type `which python3`, which should output: `/Library/Frameworks/Python.framework/Versions/3.<version>/bin/python3`. If the output is `/usr/bin/python3`, don't continue, since this is your system's Python and it is discouraged to use.

The install may take up to 10 minutes. 

```bash
python3 -m venv env # this creates the virtual environment with the name "env" in your current directory
source env/bin/activate # this activates the virtual environment "env", (env) should appear in front of your prompt
pip3 install --upgrade pip # optionally; pip and pip3 are equivalent withing a virtual environment
pip3 install -r requirements.txt
```

7. Run QualCoder from the command prompt

```bash
cd src
python3 -m qualcoder # python and python3 are equivalent withing a virtual environment
```

8. If running QualCoder in a virtual environment, to exit the virtual environment type:

```bash
deactivate
```

The command prompt will then remove the *(env)* wording.

**To start QualCoder again**

If you are not using a virtual environment:

```bash
cd Downloads/QualCoder-master
cd src 
python3 -m qualcoder
```

If you are using a virtual environment:

```bash
cd Downloads/QualCoder-master
source env/bin/activate
cd src 
python3 -m qualcoder
```

## Linux

To install from source code below, inside a virtual environment.

Depending on your operating system, you will need to download Python and its dependencies. Here are the commands for your operating system:

- If you are on **Debian based system (Debian, Ubuntu / Lubuntu / ZorinOS, Linux Mint)** :
  Install pip. This is a tool that downloads extra python modules :  `sudo apt install python3-pip`
  If you are using audio or video, install VLC (download from site) or: `sudo apt install vlc`
  If you are using the alternative Ubuntu Desktop manager **Xfce** you may need to run this: `sudo apt install libxcb-cursor0`
- If you are on **Fedora** : **There is a problem with using VLC from python. The software crashes, we are unable to find a solution to this. So audio and video cannot be used within a QualCoder project on Fedora.**
- If you are on **Arch/Manjaro Linux** : If you are using audio or video, install VLC (download from site) or: `sudo pacman -S vlc` and Install pip and venv: `sudo pacman -S python python-pip python-virtualenv`. Then you can either check the instructions below, or read the [QualCoder Arch Installation Guide](dev/qualcoder-arch/README.md#qualcoder-arch-installation-guide---as-of-december-4th-2026).

1. Download and unzip the Qualcoder folder. 

2. Then `cd` to the QualCoder folder.

For example, you may now be in this folder, where you unzipped QualCoder: 

yourcomputer:~Downloads/QualCoder-4.0

3a. Instead of the commands from 3b. onwards, run the shell file which will run all these below commands. Make this file executable (Right-click and go to Properties), then type the below command and press Enter: 

`./run_from_source_Linux.sh`

3b. Instead of using the shell script, you can enter each of these commands to set up the virtual environment and install python modules. The virtual environment will be in its own folder called env. Installing the required modules for the first time takes a while, maybe 10 minutes.

```
python3 -m venv env
source env/bin/activate
pip install --upgrade pip
pip install -r requirements.txt
```

5. Move to the inner src folder, then:
```
cd src
python3 -m qualcoder
```

6. After using QualCoder deactivate the virtual environment.

`deactivate`

**Usage any time after the install, move to the QualCoder folder then:**

```
source env/bin/activate
cd src
python3 -m qualcoder
```

To exit the environment:

`deactivate`

You can also make a .desktop file for launching QualCoder:

Create a .Desktop file for launch, enter this command (adapt it according to the location of the source code folder):

`bash -c 'cd ~/.local/share/qualcoder/src/ && ~/.local/share/qualcoder/env/bin/python3 -m qualcoder'`

 
## Setup AI features
If you want to use the AI-enhanced features in QualCoder, additional setup is needed. When you start the app for the first time, a wizard will lead you through the setup process. You can also start this later via the menu by clicking on AI > Setup Wizard. These are the main steps:
1) You will have to enable the AI and select which model you want to use. 
- If you opt for one of the variants of GPT-4 (recommended), you'll need an API key from OpenAI. Go to https://platform.openai.com/ and create an account. Then go to your personal dashboard, click on 'API keys' in the menu on the left, create a key and enter it in the setting dialog of QualCoder. To use these models, you'll also need to purchase 'credits' from OpenAI. $5 seems to be the minimal amount you can pay, which will go a long way. The cost of a single request to the AI is usually in the order of a few cents only.  
- You can also use ["Blablador"](https://helmholtz-blablador.fz-juelich.de), a free service offered by the German academic research agency Helmholtz Society. This service runs open-source models (Mixtral 8x7b being the largest at the moment) and is very privacy-friendly, storing no data at all. The quality of the output is usable for simple questions, but not yet on par with GPT-4 from OpenAI. If you want to use Blablador, you'll need an API-key from the Helmholtz Society. You can sign up with you university account or Github, Google, ORCID. Follow the [instructions here](https://sdlaml.pages.jsc.fz-juelich.de/ai/guides/blablador_api_access/).
- You can switch between the different models at any time by using the Settings menu (AI > Settings).
2) On the first start of the AI, QualCoder will automatically download some additional components which are needed to analyze your documents locally (this model: https://huggingface.co/intfloat/multilingual-e5-large). This will take a while, please be patient.
- If you want to enable/disable the AI functionality later or change settings, click on AI > Settings.

## Lexicometry (text statistics)
The Analysis menu contains a "Lexicometry (text statistics)" entry which opens a dialog with five tabs. The Corpus tab builds an analysable corpus from the project (if all codes are selected the whole documents are used, otherwise only the coded texts of the selected codes; codes, cases and file/case attributes serve as analysis variables), with tokenisation, built-in stopwords (FR/EN/...) and optional light stemming, and a sparse forms x segments lexical table with active vs supplementary forms. The Statistics and Graphs tabs are two side-by-side result panels sharing the same parameters (partition variable, minimum frequency); graphs are drawn directly in the dialog with matplotlib canvases and can also be opened in a separate non-blocking window. All analyses are computed by the pure-Python `irastats` package (unit-tested without a GUI):
- Statistics tab - a single Calculate button runs all the statistics into one report: text statistics (descending report: total occurrences, active/supplementary forms, decreasing frequency table, hapax, breakdown by partition variable) and specificities (chi-square: per form and per category of a partition variable, signed chi-square and two-sided p-value (scipy.stats.chi2, shown with 3 decimals, <0.001 when smaller), configurable probability threshold (default 0.05), over/under-represented forms in green/red); CSV, HTML and ODT export.
- Graphs tab - correspondence analysis (CA): SVD of the standardized residuals (numpy only), eigenvalues, form and modality coordinates, factor map on axes 1x2 (matplotlib embedded in the dialog, popout button, PNG export), coordinates CSV.
- Graphs tab - similarity graph: co-occurrences of forms within segments (networkx), association measure configurable (Jaccard by default, or chi2/phi-squared), adjustable edge threshold, Louvain community detection and halo of a selected form, force-directed matplotlib graph embedded in the dialog (popout button, PNG export).
- Reinert classification tab (CHD): initial context unit segmentation (~40 occurrences, bounded by punctuation), forms x initial context unit matrix of active forms (frequency >= 3), top-down binary splits maximizing the chi-square between classes (Reinert 1983/1990, iterative reassignment, up to ~10 classes), class profiles with signed specificities, most representative initial context units per class, dendrogram of the classification tree (one color per class, most representative forms listed under each class, embedded with popout button) and CA of forms x classes (embedded with popout button, PNG export), CSV export. Defaults follow IRaMuTeQ and are adjustable.
- Topics tab: BERT-based topic modeling of the corpus with sentence-transformers embeddings (already used by the AI features), clustering (HDBSCAN if installed, else KMeans) and c-TF-IDF topic words; unit of analysis selectable (coded segments, whole documents, or initial context units ~40 occurrences); topic table, sizes chart, distribution of topics by code/case/document/attribute (table + stacked bar chart embedded with popout buttons, CSV), and CSV export. No new heavy dependency.
- IRaMuTeQ export: writes the corpus in the IRaMuTeQ text format (one "**** *code_<modality> *cas_<modality> *doc_<modality> ..." block per segment (native IRaMuTeQ variable format)) so results can be checked in the original IRaMuTeQ software.

## License
QualCoder is distributed under the LGPLv3 LICENSE.

##  Citation APA style

Curtain, C. Dröge, K. Missaghieh--Poncet, J. Salomón, L. (2026) QualCoder 4.0 [Computer software]. Retrieved from
https://github.com/ccbogel/QualCoder/releases/tag/4.0

Previous version

Curtain, C. Dröge, K. Missaghieh--Poncet, J. Salomón, L. (2026) QualCoder 3.8.2 [Computer software]. Retrieved from
https://github.com/ccbogel/QualCoder/releases/tag/3.8.2

## Authors 

**Creator**

**Dr. Colin Curtain** BPharm GradDipComp PhD Pharmacy lecturer at the University of Tasmania. I obtained a Graduate Diploma in Computing in 2011. I have developed my Python programming skills from this time onwards. The QualCoder project originated from my use of RQDA during my PhD - *Evaluation of clinical decision support provided by medication review software*. My original and now completely deprecated PyQDA software on PyPI was my first attempt at creating qualitative software. The reason for creating the software was that during my PhD RQDA did not always install or work well for me, but I did realise that I could use the same SQLite database and access it with Python. The current database is different from the older RQDA version. This is an ongoing hobby project, perhaps a labour of love, which I utilise with some Masters's and Ph.D. students whom I supervise. https://www.utas.edu.au/profiles/staff/umore/colin-curtain

https://discover.utas.edu.au/Colin.Curtain/publications

**Artificial intelligence features and more:** 

**Dr. rer. soc. Kai Dröge,** [University for Applied Science](https://www.hslu.ch/de-ch/hochschule-luzern/ueber-uns/personensuche/profile/?pid=823), Lucerne, Switzerland and [Institute for Social Research](https://www.ifs.uni-frankfurt.de/personendetails/kai-droege.html) Frankfurt, Germany. Kai is an experienced researcher and teacher of qualitative methods. His research interests are wide-ranging and include the sociology of emotions and intimate relationships, digital life and new media, and questions of economic and labor sociology. Recently, he has focused on the methodological challenges and opportunities of integrating AI into qualitative research. He is also the creator of [noScribe](https://github.com/kaixxx/noScribe#readme), a popular open-source transcription tool aimed especially at qualitative interviews.

**Dr. Justin Missaghieh--Poncet**
[Université de Pau et des Pays de l'Adour](https://www.univ-pau.fr/fr/index.html), France. Justin is a geography researcher, who works on the relationship between societies and their environment, with particular attention to energy and ecological transitions. Testing, translations into French, Webmaster of QualCoder.org and Linux version maintainer.

**Psic. Lorenzo Salomón Cárdenas**
[Universidad Autónoma de Sinaloa](https://www.uas.edu.mx/), México. Testing, software development enthusiast, translations into Spanish. Freelance Researcher and Human Rights Activist.

## Leave a review

If you like QualCoder and find it useful for your work. Please leave a review on these sites:

https://www.saashub.com/qualcoder-alternatives

https://alternativeto.net/software/qualcoder

Also, if you like Qualcoder a lot and want to advertise interest in its use, please write an article about your experience using QualCoder.

## Other sources of information about QualCoder 

Literature about QualCoder. Literature from authors not listed above may potentially be inaccurate or relate to older versions.

Downloads of executables from other web sites. We do not endorse downloading of executables from anywhere other than the GitHub QualCoder releases page or the Codeberg equivalent: https://codeberg.org/qualcoder.

