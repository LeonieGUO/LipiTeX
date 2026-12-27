% lipitex-article.cls
% Scholarly article class for philology, Indology, Tibetology, Tangutology & linguistics
\NeedsTeXFormat{LaTeX2e}
\ProvidesClass{lipitex-article}[2026/12/27 v0.1.0 LipiTeX scholarly article class]

% Forward unknown options cleanly to lipitex or article
\DeclareOption*{%
  \PassOptionsToPackage{\CurrentOption}{lipitex}%
}
\ProcessOptions\relax

\LoadClass[11pt,a4paper]{article}

% Page geometry & scholarly typography
\RequirePackage[margin=2.6cm]{geometry}
\RequirePackage{microtype}
\RequirePackage{setspace}
\RequirePackage{booktabs}
\RequirePackage{xcolor}
\RequirePackage[
  colorlinks=true,
  linkcolor=black!75!blue,
  citecolor=black!75!blue,
  urlcolor=black!75!blue
]{hyperref}

% Load core LipiTeX multilingual engine
\RequirePackage{lipitex}

% Generous line spacing to accommodate stacked Tibetan & Devanagari diacritics
\setstretch{1.22}
\setlength{\parskip}{0.35em}
\setlength{\parindent}{1.5em}

% Clean scholarly section styling
\RequirePackage{titlesec}
\titleformat{\section}
  {\normalfont\large\bfseries}
  {\thesection.}
  {0.6em}
  {}
\titleformat{\subsection}
  {\normalfont\normalsize\bfseries}
  {\thesubsection}
  {0.6em}
  {}

% Abstract styling
\renewenvironment{abstract}{%
  \small
  \begin{center}
    {\bfseries \abstractname\vspace{-.3em}\vspace{\z@}}
  \end{center}
  \quotation
}{%
  \endquotation
}

\endinput
