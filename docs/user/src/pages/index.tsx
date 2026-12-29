import type {ReactNode} from 'react';
import clsx from 'clsx';
import Link from '@docusaurus/Link';
import useDocusaurusContext from '@docusaurus/useDocusaurusContext';
import useBaseUrl from '@docusaurus/useBaseUrl';
import {useColorMode} from '@docusaurus/theme-common';
import Layout from '@theme/Layout';
import Heading from '@theme/Heading';

import styles from './index.module.css';

function HomepageHeader() {
  const {siteConfig} = useDocusaurusContext();
  const {colorMode} = useColorMode();
  const headerUrl = useBaseUrl(colorMode === 'dark' ? '/img/header-dark.svg' : '/img/header.svg');
  return (
    <header className={clsx('hero hero--primary', styles.heroBanner)}>
      <div className="container">
        <div style={{ marginBottom: '2rem' }}>
          <img src={headerUrl} alt="Electricity Prices & Planning" style={{ maxWidth: '600px', width: '100%', height: 'auto' }} />
        </div>
        <Heading as="h1" className="hero__title">
          {siteConfig.title}
        </Heading>
        <p className="hero__subtitle">{siteConfig.tagline}</p>
        <div className={styles.buttons}>
          <Link
            className="button button--secondary button--lg"
            to="/intro">
            Get Started →
          </Link>
        </div>
      </div>
    </header>
  );
}

function HomepageFeatures() {
  return (
    <section className={styles.features}>
      <div className="container">
        <div className="row">
          <div className={clsx('col col--4')}>
            <div className="text--center padding-horiz--md">
              <h3>⚡ When to use electricity</h3>
              <p>
                Best and peak price periods turn on during the cheapest and most expensive stretches of a day. Switch the dishwasher, the car charger or the heating with them.
              </p>
            </div>
          </div>
          <div className={clsx('col col--4')}>
            <div className="text--center padding-horiz--md">
              <h3>🔌 Your price source</h3>
              <p>
                Tibber, Octopus Energy in Germany, or exchange prices with your own fees for other contracts that follow the exchange.
              </p>
            </div>
          </div>
          <div className={clsx('col col--4')}>
            <div className="text--center padding-horiz--md">
              <h3>🔭 What tomorrow brings</h3>
              <p>
                Tomorrow’s prices, levels and periods as soon as they are published, and an optional forecast for the days after.
              </p>
            </div>
          </div>
        </div>
        <div className="row margin-top--lg">
          <div className={clsx('col col--4')}>
            <div className="text--center padding-horiz--md">
              <h3>🤖 Actions and blueprints</h3>
              <p>
                Ask for the best window for a job of a given length, or start from a blueprint for appliances, heating, charging and batteries.
              </p>
            </div>
          </div>
          <div className={clsx('col col--4')}>
            <div className="text--center padding-horiz--md">
              <h3>🎨 Dashboard cards</h3>
              <p>
                Cards for the price now, the coming hours and the price chart come with the integration.
              </p>
            </div>
          </div>
          <div className={clsx('col col--4')}>
            <div className="text--center padding-horiz--md">
              <h3>☀️ Solar and feed-in</h3>
              <p>
                Enter what you get for feeding in and see the best times to feed in.
              </p>
            </div>
          </div>
        </div>
      </div>
    </section>
  );
}

export default function Home(): ReactNode {
  const {siteConfig} = useDocusaurusContext();
  return (
    <Layout
      title="Home"
      description="Run appliances when electricity is cheap: quarter-hourly prices from Tibber, Octopus Energy Germany or the electricity exchange in Home Assistant">
      <HomepageHeader />
      <main>
        <HomepageFeatures />
      </main>
    </Layout>
  );
}
