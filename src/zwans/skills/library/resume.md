---
when: make|write|build|create|improve|fix|update|tailor|rewrite|review|polish|redo|need|want ... my resume|my résumé|my CV|a resume|a résumé|a CV|the resume|curriculum vitae
---
# A resume that is true and gets read

Two rules come before the rest. **Everything on it must be true**, since the person has to
defend each line in an interview. **It's read in seconds**, so the best evidence goes first.

## 1. Match the job to the evidence

Read the person's notes and the job posting. For each thing the posting asks for, find the
proof in the notes and sort it:

- **Yes:** they did it at work. It goes in, in the posting's own words ("PostgreSQL", "CI/CD").
- **Partly:** a course, a weekend, a neighbour of the real thing. Leave it out, or say exactly
  what it was.
- **No:** it's not in the notes. It does not go on the resume in any form, not even under
  Skills. You'll tell the user about it at the end.

No posting? Ask which kind of job it's for, or write for the last job's title.

Keep the job titles, dates, employers and numbers exactly as the notes have them. Don't work
out new numbers ("77% faster", "7 years"): give the ones in the notes, before and after.

## 2. The shape

One page (400 words or so) under ten years of experience, two at most. One column, plain
headings, no tables, icons, photo or skill bars: software reads it before a person does.

```markdown
# Full Name
City | email | phone | link

Two sentences: what they do, the strongest true match to this job, and one result.

## Experience
### Title, Employer
*Mon YYYY to Mon YYYY*
- three to five bullets for the newest job, two or three for older ones

## Skills
Languages: ... | Data: ... | Tools: ...

## Education
Degree, School, year
```

Newest first. Leave out age, family, religion, photo, full street address, "references
available", and a grade that doesn't help. Leave out old jobs that say nothing about this one,
or give them one line if they'd leave a gap.

## 3. The bullets

What changed, by how much, and how. Laszlo Bock, who ran hiring at Google, puts it as
"accomplished X, as measured by Y, by doing Z". It's a way to check a bullet has all three
parts, not a sentence to repeat.

- Weak: "Responsible for the reporting service."
- Strong: "Cut the nightly report from 6 hours to 40 minutes by batching its database writes."

Start with a past-tense verb (Cut, Built, Moved, Wrote, Led), present tense for what they still
do. Use a different verb each time. No "I" or "my". No number in the notes? Say what it was for or who used it; never make
one up. Cut "passionate", "results-driven", "proven track record", "team player": they're
claims with no evidence.

## 4. Check, then finish

- [ ] Find each number, date, title and tool in the notes. Not there? Take it out
- [ ] Nothing from the posting appears that the notes don't back up
- [ ] The first third of the page shows the best match to this job
- [ ] Each bullet has a verb and a result, or says who it served
- [ ] No blanks like `[your city]`, no comments to the user inside the file

The file holds only the resume. In your reply, tell the user:

1. what the posting asks for that they don't have, so they can prepare for the question;
2. what would make it stronger, as questions ("How many requests a day did it handle?").

More: [Harvard's resume guide](https://careerservices.fas.harvard.edu/resources/create-a-strong-resume/),
[CareerOneStop](https://www.careeronestop.org/JobSearch/Resumes/resumes.aspx).
