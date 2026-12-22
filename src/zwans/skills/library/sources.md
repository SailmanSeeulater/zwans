# Where to look, by subject

Open the first source that fits, find the part you need, and say where a fact came from. These
are the official or best-known ones, so prefer them to whatever a search puts first. If a link
is gone, search for its title.

## Building and running software

- **Deployment:** [The Twelve-Factor App](https://12factor.net/) for how a service should be
  set up; [Docker build practices](https://docs.docker.com/build/building/best-practices/);
  [Google's SRE books](https://sre.google/books/), free, for keeping it up. Before any deploy:
  can you undo it, and how will you know it broke?
- **GitHub:** [Actions](https://docs.github.com/en/actions),
  [Pages](https://docs.github.com/en/pages),
  [releases](https://docs.github.com/en/repositories/releasing-projects-on-github),
  [the gh command](https://cli.github.com/manual/).
  [Pro Git](https://git-scm.com/book/en/v2), free. In trouble: [Oh Shit, Git!?!](https://ohshitgit.com/)
- **Running an open source project:** [Open Source Guides](https://opensource.guide/),
  [Conventional Commits](https://www.conventionalcommits.org/en/v1.0.0/).
- **Java:** [dev.java](https://dev.java/learn/) teaches current Java;
  [Oracle's docs](https://docs.oracle.com/en/java/) have the API for each version;
  [Google's style guide](https://google.github.io/styleguide/javaguide.html). Check the
  project's version first (`pom.xml`, `build.gradle`): records, `var` and virtual threads
  aren't in old ones.
- **Python:** [docs.python.org](https://docs.python.org/3/),
  [pytest](https://docs.pytest.org/en/stable/).
- **Web pages:** [MDN](https://developer.mozilla.org/en-US/docs/Learn_web_development) for how
  anything works, [web.dev on speed](https://web.dev/articles/vitals),
  [React](https://react.dev/learn),
  [Google's search guide](https://developers.google.com/search/docs/fundamentals/seo-starter-guide).
- **Accessibility:** [web.dev's course](https://web.dev/learn/accessibility),
  [Inclusive Components](https://inclusive-components.design/).
- **Databases:** [PostgreSQL](https://www.postgresql.org/docs/current/),
  [Use The Index, Luke](https://use-the-index-luke.com/) for slow queries.
- **Security:** [OWASP cheat sheets](https://cheatsheetseries.owasp.org/), one page per
  subject; [MDN's guides](https://developer.mozilla.org/en-US/docs/Web/Security/Practical_implementation_guides).

## Writing

- **Plain writing:** George Orwell's six rules, near the end of
  [Politics and the English Language](https://www.orwellfoundation.com/the-orwell-foundation/orwell/essays-and-other-works/politics-and-the-english-language/):
  no worn-out figures of speech, the short word, cut what can be cut, active over passive,
  everyday English over jargon, and break any of these before writing something ugly.
- **Essays:** Paul Graham, [Writing, Briefly](https://paulgraham.com/writing44.html).
- **For the public:** [the US plain language guide](https://digital.gov/guides/plain-language).
- **Documentation:** [Diátaxis](https://diataxis.fr/): a tutorial, a how-to, a reference and an
  explanation are four different documents. Know which one you're writing.

## Design and art

- **Principles:** [Dieter Rams](https://www.vitsoe.com/us/about/good-design),
  [Laws of UX](https://lawsofux.com/).
- **Detail and motion:** Rauno Freiberg,
  [Invisible Details of Interaction Design](https://rauno.me/craft/interaction-design).
- **Showing information:** Bret Victor, [Magic Ink](https://worrydream.com/MagicInk/).
- **Type:** Matthew Butterick, [Practical Typography](https://practicaltypography.com/).
- **Drawing:** [Drawabox](https://drawabox.com/), free lessons from lines to solid forms.
- **Making things at all:** Austin Kleon, [Steal Like an Artist](https://austinkleon.com/steal/).

Learn how someone works, then make your own thing. Don't copy a living artist's style or work.

## Pictures, 3D and video

- **Generating pictures on a Mac:** [mflux](https://github.com/mflux-community/mflux).
  Describe the subject, place, light, lens and mood, in that order; change one thing at a time
  and keep the seed.
- **Generating video on a Mac:** [ltx-2-mlx](https://github.com/dgrauet/ltx-2-mlx). Short shots,
  one simple movement each, started from a good still.
- **Joining and cutting:** [ffmpeg's filters](https://ffmpeg.org/ffmpeg-filters.html), or the
  MakeVideo tool.
- **Blender:** [manual](https://docs.blender.org/manual/en/latest/),
  [Python API](https://docs.blender.org/api/current/).
- **Adobe:** [Photoshop](https://helpx.adobe.com/photoshop/user-guide.html),
  [Illustrator](https://helpx.adobe.com/illustrator/user-guide.html).

## Nothing here fits

Look for the official documentation, then for the person who made the thing or teaches it. Two
independent sources that agree beat one that sounds sure. For something open source, load
`open-source.md`.
